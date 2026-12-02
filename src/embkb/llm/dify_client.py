"""调 Dify 主管问答（多智能体 Chatflow）的流式客户端，产出可直接序列化成 SSE 的帧。"""
import json
import asyncio
import re
from collections.abc import AsyncIterator

import httpx

from embkb.config import settings
from embkb.core import steps as S
from embkb.llm.memory import memory

# session_id → Dify conversation_id 映射（存 memory 附属信息位，和会话同 TTL，重启不丢），用于同一会话的追问上下文。


_THINK_OPEN = "<think>"
_THINK_CLOSE = "</think>"


def _strip_think_static(text: str) -> str:
    """把已完整的文本里的推理块一次剥掉（正则版），给收尾兜底用（无需跨帧状态）。"""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


class _ThinkStripper:
    """跨帧剥离推理块（标签可能被流切成两半，需按状态扣住半个开标签），只放行块外文字；在后端做是因为前端 DOMPurify 会留标签内文字。"""

    def __init__(self) -> None:
        self._buf = ""
        self._in_think = False

    def feed(self, chunk: str) -> str:
        self._buf += chunk
        out: list[str] = []
        while True:
            if self._in_think:
                j = self._buf.find(_THINK_CLOSE)
                if j < 0:
                    break  # 还没闭合，继续等（这段永远不产出）
                self._buf = self._buf[j + len(_THINK_CLOSE):]
                self._in_think = False
                continue

            i = self._buf.find(_THINK_OPEN)
            if i >= 0:
                out.append(self._buf[:i])
                self._buf = self._buf[i + len(_THINK_OPEN):]
                self._in_think = True
                continue

            # 没有完整的开标签。但末尾可能是它的前几个字符（跨帧），扣住。
            hold = 0
            for k in range(1, len(_THINK_OPEN)):
                if self._buf.endswith(_THINK_OPEN[:k]):
                    hold = k
                    break
            if hold:
                out.append(self._buf[:-hold])
                self._buf = self._buf[-hold:]
            else:
                out.append(self._buf)
                self._buf = ""
            break
        return "".join(out)

    def flush(self) -> str:
        """流结束时吐出扣着的尾巴；未闭合的推理块整段丢弃。"""
        rest = "" if self._in_think else self._buf
        self._buf = ""
        return rest


def _step_frames(event: str, dd: dict) -> list[tuple[str, str, str]]:
    """Dify 的一个事件 → 零个或多个 (图标, 文案, 说明) 步骤帧；只挑用户有意义的事件（思考/工具调用/完成），Thought、ROUND 起止不报。"""
    if event == "workflow_started":
        return [(S.ICON_THINK, "正在思考...", "主管 Agent 正在规划")]
    if event == "node_started" and dd.get("node_type") == "agent":
        return [(S.ICON_THINK, "正在思考...", "多智能体编排")]
    if event == "agent_log":
        label = str(dd.get("label") or "")
        # CALL 事件只报 success 那条（start 时还没有参数可显示）。
        if label.startswith("CALL ") and dd.get("status") == "success":
            inner = (dd.get("data") or {}).get("output") or {}
            args = inner.get("tool_call_input") or {}
            query = str(args.get("query") or "")[:120]
            return [(S.ICON_TOOL, f"调用 {label[5:]}", query)]
        return []
    if event == "node_finished" and dd.get("node_type") == "agent":
        secs = dd.get("elapsed_time")
        detail = f"用时 {float(secs):.1f}s" if isinstance(secs, (int, float)) else ""
        return [(S.ICON_TOOL_DONE, "多智能体完成", detail)]
    return []


def _build_payload(query: str, session_id: str, response_mode: str) -> dict:
    """组装 Dify chat-messages 请求体。"""
    return {
        "query": query,
        "inputs": {},
        "response_mode": response_mode,  # "streaming" 流式 / "blocking" 非流式
        "user": session_id,  # Dify 用它区分用户
        "conversation_id": memory.get_meta(session_id) or "",  # 空 = 新会话
    }


async def stream_dify(query: str, session_id: str) -> AsyncIterator[dict]:
    """流式调 Dify 主管问答，产出与另两条路同形状的 SSE 帧（step/content）；content 为增量，兼容累计式与增量式 answer，失败一律抛异常。message_end 时记住 conversation_id 供追问。"""
    if not settings.dify_api_key:
        raise RuntimeError("未配置 DIFY_API_KEY，请在 .env 里填上 Dify「主管问答」的 API Key")

    url = f"{settings.dify_base_url.rstrip('/')}/chat-messages"
    headers = {
        "Authorization": f"Bearer {settings.dify_api_key}",
        "Content-Type": "application/json",
    }
    payload = await asyncio.to_thread(_build_payload, query, session_id, "streaming")

    # 见到 502 先查系统代理：httpx 默认 trust_env=True 会把 localhost 请求丢给代理；代理关着时这行不用改。
    prev = ""  # 上一帧的原始 answer，用来判它是累计式还是增量式
    stripper = _ThinkStripper()
    emitter = S.StepEmitter()
    emitted = 0  # 已经发出去的可见字符数，收尾兜底要靠它判断"是不是一个字都没出"

    async with httpx.AsyncClient(timeout=180, trust_env=False) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):  # 只处理 data: 开头的 SSE 行
                    continue
                data = json.loads(line[6:])
                event = data.get("event")
                if event == "message":
                    answer = data.get("answer", "")
                    if not answer:
                        continue
                    # 前缀式取差（兼容累计式），否则按增量原样收。
                    delta = answer[len(prev):] if answer.startswith(prev) else answer
                    prev = answer
                    if delta:
                        visible = stripper.feed(delta)
                        if visible:
                            emitted += len(visible)
                            yield {"content": visible}
                    continue

                for icon, label, detail in _step_frames(event, data.get("data") or {}):
                    yield emitter(icon, label, detail)

                if event == "message_end":
                    rest = stripper.flush()
                    if rest:
                        emitted += len(rest)
                        yield {"content": rest}
                    cid = data.get("conversation_id")
                    if cid:
                        await asyncio.to_thread(memory.set_meta, session_id, cid)

                if event == "workflow_finished":
                    dd = data.get("data") or {}
                    status = dd.get("status")
                    # Dify 执行失败（status != succeeded）必须如实抛错，不能装成空回答（前端会整条删掉，用户看不到原因）。
                    if status and status != "succeeded":
                        detail = str(dd.get("error") or "").strip()[:200]
                        raise RuntimeError(
                            f"Dify 执行失败（{status}）"
                            + (f"：{detail}" if detail else "")
                        )

                if event == "workflow_finished" and emitted == 0:
                    # 收尾兜底：一个字都没发出去时，拿 workflow_finished 的权威 answer 剥壳补上（正文为空会被前端当消息删除）。
                    final = ((data.get("data") or {}).get("outputs") or {}).get("answer") or ""
                    fallback = _strip_think_static(final)
                    if fallback:
                        emitted += len(fallback)
                        yield {"content": fallback}
                    yield emitter(S.ICON_ANSWER, "回答完成", "")
