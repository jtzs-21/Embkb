"""会话记忆：SessionMemory 进程内 dict，RedisSessionMemory 存 Redis，接口一致可互换。"""

import json
import time

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    message_to_dict,
    messages_from_dict,
)

TITLE_CHARS = 40

_META_MARK = "meta:"


def title_of(messages: list[BaseMessage]) -> str:
    """从一段历史里挑出当标题用的那句话（取最近一轮提问，对 ltrim 裁剪免疫）。"""
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            text = content_to_text(message.content).strip().replace("\n", " ")
            return text[:TITLE_CHARS]
    return ""


def content_to_text(content) -> str:
    """把消息内容统一成字符串（content 可能是 str 或内容块列表）。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                parts.append(str(block.get("text") or ""))
        return "".join(parts)
    return str(content or "")


def trim_history(messages: list[BaseMessage], max_characters: int = 12000) -> list[BaseMessage]:
    """按完整问答轮次从尾部保留预算内历史，不截断单条内容。"""
    kept = []
    used = 0
    end = len(messages)
    while end > 0:
        start = end - 1
        while start > 0 and not isinstance(messages[start], HumanMessage):
            start -= 1
        pair = messages[start:end]
        size = sum(len(content_to_text(m.content)) for m in pair)
        if used + size > max_characters:
            break
        kept[0:0] = pair
        used += size
        end = start
    return kept


def render_history(messages: list[BaseMessage]) -> str:
    """把一段历史渲染成「用户：…／助手：…」，一行一条，生成与追问改写共用同一渲染。"""
    return "\n".join(
        f"{'用户' if isinstance(m, HumanMessage) else '助手'}：{content_to_text(m.content)}"
        for m in trim_history(messages)
    )


class SessionMemory:
    """内存级会话记忆：session_id → 消息历史列表。"""

    def __init__(self, max_messages: int = 20, max_sessions: int = 100):
        self._store: dict[str, list[BaseMessage]] = {}
        self._updated: dict[str, float] = {}
        # 附属信息单独存，混进消息列表会被 ltrim 裁掉、也会被当对话喂给模型。
        self._meta: dict[str, str] = {}
        self._max = max_messages
        self._max_sessions = max_sessions

    @property
    def ttl_seconds(self) -> int | None:
        """进程内后端没有过期概念，返回 None（两个后端同名，调用方不用分支）。"""
        return None

    def get_history(self, session_id: str) -> list[BaseMessage]:
        """返回该会话的历史消息（副本，避免调用方误改内部状态）。"""
        return list(self._store.get(session_id, []))

    def add_pair(self, session_id: str, user_message: str, ai_reply: str, *, replay: dict | None = None) -> None:
        """把一轮「用户消息 + AI 回复」存入会话历史。"""
        history = self._store.setdefault(session_id, [])
        history.append(HumanMessage(content=user_message))
        history.append(AIMessage(content=ai_reply, additional_kwargs={"rag_replay": replay} if replay else {}))
        self._updated[session_id] = time.time()
        if len(history) > self._max:
            del history[:-self._max]
        if len(self._store) > self._max_sessions:
            oldest = next(iter(self._store))
            del self._store[oldest]
            self._updated.pop(oldest, None)  # 别留下孤儿时间戳

    def clear(self, session_id: str) -> bool:
        """清空指定会话的记忆。"""
        self._updated.pop(session_id, None)
        # 附属信息跟着一起删（和 Redis 版一致）：留着会让下一段会话误接上别人的上下文。
        self._meta.pop(session_id, None)
        if session_id in self._store:
            del self._store[session_id]
            return True
        return False

    def list_sessions(self, kind: str | None = None) -> list[dict]:
        """列出已有会话，**最近写入的在前**。"""
        rows = []
        for session_id, history in self._store.items():
            if kind and not session_id.startswith(f"{kind}-"):
                continue
            rows.append(
                {
                    "session_id": session_id,
                    "title": title_of(history) or session_id,
                    "updated_at": self._updated.get(session_id),
                    "message_count": len(history),
                    "kind": session_id.split("-", 1)[0],
                }
            )
        rows.sort(key=lambda r: r["updated_at"] or 0, reverse=True)
        return rows

    def get_meta(self, session_id: str) -> str | None:
        """跟会话关联的一小段附属信息（目前只有 Dify 的 conversation_id）。"""
        return self._meta.get(session_id)

    def set_meta(self, session_id: str, value: str) -> None:
        self._meta[session_id] = value


class RedisSessionMemory:
    """Redis 版会话记忆：历史跨重启保留，TTL 到期自动过期，接口与 SessionMemory 一致可互换。"""

    def __init__(
        self,
        client,
        *,
        prefix: str = "embkb:session:",
        max_messages: int = 20,
        ttl_seconds: int = 7 * 24 * 3600,
    ):
        if not prefix:
            raise ValueError("prefix 不能为空——空前缀会和同一个 Redis 上其他项目的 key 撞上")
        self._client = client
        self._prefix = prefix
        self._max = max_messages
        self._ttl = ttl_seconds

    @property
    def ttl_seconds(self) -> int:
        return self._ttl

    def _key(self, session_id: str) -> str:
        return f"{self._prefix}{session_id}"

    def _meta_key(self, session_id: str) -> str:
        """附属信息的键（与会话键共用前缀，list_sessions 扫描时靠 _META_MARK 跳过）。"""
        return f"{self._prefix}{_META_MARK}{session_id}"

    def get_history(self, session_id: str) -> list[BaseMessage]:
        """返回该会话的历史消息（最旧的在前）。"""
        raw = self._client.lrange(self._key(session_id), 0, -1)
        if not raw:
            return []
        # redis-py 在 decode_responses=True 时返回 str；否则是 bytes
        payloads = [
            json.loads(item if isinstance(item, str) else item.decode("utf-8"))
            for item in raw
        ]
        return messages_from_dict(payloads)

    def add_pair(self, session_id: str, user_message: str, ai_reply: str, *, replay: dict | None = None) -> None:
        """把一轮「用户消息 + AI 回复」存入会话历史（pipeline 一次发追加+裁剪+续期）。"""
        key = self._key(session_id)
        pipe = self._client.pipeline()
        assistant = AIMessage(content=ai_reply, additional_kwargs={"rag_replay": replay} if replay else {})
        for message in (HumanMessage(content=user_message), assistant):
            pipe.rpush(key, json.dumps(message_to_dict(message), ensure_ascii=False))
        pipe.ltrim(key, -self._max, -1)
        pipe.expire(key, self._ttl)
        pipe.execute()

    def clear(self, session_id: str) -> bool:
        """清空指定会话的记忆。返回是否真的删掉了东西。"""
        removed = self._client.delete(self._key(session_id))
        # 附属信息跟着一起删：留着会让下一段会话误接上别人的上下文。
        self._client.delete(self._meta_key(session_id))
        return bool(removed)

    def list_sessions(self, kind: str | None = None) -> list[dict]:
        """列出已有会话，最近写入的在前（按剩余 TTL 降序）；updated_at 仅在 TTL 正常时给出，否则 None。"""
        pattern = f"{self._prefix}{kind}-*" if kind else f"{self._prefix}*"
        # SCAN 不保证不重复，先 set 去重（不用 KEYS：会阻塞共用的 Redis 实例）。
        keys = {
            k
            for k in self._client.scan_iter(match=pattern, count=200)
            if not k[len(self._prefix):].startswith(_META_MARK)
        }
        if not keys:
            return []

        # 一个 pipeline 把每个键的三条命令一起发，别一个会话三次往返。
        pipe = self._client.pipeline()
        for key in keys:
            pipe.ttl(key)
            pipe.llen(key)
            pipe.lrange(key, -4, -1)  # 只看尾部几条，够找到最近那句提问
        results = pipe.execute()

        now = time.time()
        rows = []
        for i, key in enumerate(keys):
            ttl, count, tail = results[i * 3], results[i * 3 + 1], results[i * 3 + 2]
            session_id = key[len(self._prefix):]
            payloads = [
                json.loads(item if isinstance(item, str) else item.decode("utf-8"))
                for item in (tail or [])
            ]
            title = title_of(messages_from_dict(payloads)) or session_id
            rows.append(
                {
                    "session_id": session_id,
                    "title": title,
                    "updated_at": now - (self._ttl - ttl) if ttl and ttl > 0 else None,
                    "message_count": count,
                    "kind": session_id.split("-", 1)[0],
                    "_ttl": ttl,
                }
            )
        rows.sort(key=lambda r: r.pop("_ttl"), reverse=True)
        return rows

    def get_meta(self, session_id: str) -> str | None:
        """跟会话关联的一小段附属信息（目前只有 Dify 的 conversation_id）。"""
        value = self._client.get(self._meta_key(session_id))
        if value is None:
            return None
        return value if isinstance(value, str) else value.decode("utf-8")

    def set_meta(self, session_id: str, value: str) -> None:
        """存附属信息，跟会话用同一个 TTL（避免消息还在而 conversation_id 先过期）。"""
        self._client.set(self._meta_key(session_id), value, ex=self._ttl)
