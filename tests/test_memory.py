"""`SessionMemory`（进程内那份）的单元测试：读写与列表字段契约；不联网不碰 Redis，Redis 版由 `eval/api_smoke.py` 量。"""

import time

from embkb.core.memory import SessionMemory, content_to_text, title_of
from langchain_core.messages import AIMessage, HumanMessage


def _mem() -> SessionMemory:
    return SessionMemory()


# --- 基本读写 -------------------------------------------------------------

def test_add_pair_then_get_history_roundtrip():
    m = _mem()
    m.add_pair("kb-a", "STM32F103 用什么内核？", "Cortex-M3。")
    history = m.get_history("kb-a")
    assert [type(x).__name__ for x in history] == ["HumanMessage", "AIMessage"]
    assert history[0].content == "STM32F103 用什么内核？"


def test_get_history_is_a_copy():
    """拿到的是副本：改它不该动到内部状态，两个调用方互相也不该串。"""
    m = _mem()
    m.add_pair("kb-a", "q", "a")
    first = m.get_history("kb-a")
    first.append(HumanMessage(content="外部塞进来的"))
    assert len(m.get_history("kb-a")) == 2


def test_clear_removes_session_and_its_timestamp():
    m = _mem()
    m.add_pair("kb-a", "q", "a")
    assert m.clear("kb-a") is True
    assert m.get_history("kb-a") == []
    assert m.list_sessions() == []
    assert m.clear("kb-a") is False  # 再删一次是 False


# --- 列表：标题 -----------------------------------------------------------

def test_title_uses_the_latest_question_not_the_first():
    """标题取最近一轮的提问（取第一条的话 ltrim 裁掉首条后会当着用户面改名）。"""
    m = _mem()
    m.add_pair("kb-a", "第一轮的问题", "答一")
    for i in range(2, 13):
        m.add_pair("kb-a", f"第{i}轮的问题", f"答{i}")
    # 进程内后端上限 20 条 → 第一轮已经被裁掉了
    assert len(m.get_history("kb-a")) == 20
    assert not any(x.content == "第一轮的问题" for x in m.get_history("kb-a"))
    assert m.list_sessions()[0]["title"] == "第12轮的问题"


def test_title_falls_back_to_session_id_when_no_human_message():
    m = _mem()
    # 直接塞一段只有 AI 回复的历史（真实路径不会这样，但列表接口不该因此崩）
    m._store["kb-x"] = [AIMessage(content="只有回复")]
    assert m.list_sessions()[0]["title"] == "kb-x"


def test_title_is_truncated_and_newlines_flattened():
    m = _mem()
    m.add_pair("kb-a", "这是一句很长的问题" * 10 + "\n换行", "答")
    title = m.list_sessions()[0]["title"]
    assert len(title) == 40
    assert "\n" not in title


# --- 列表：排序与字段 -----------------------------------------------------

def test_sessions_sorted_by_most_recently_written():
    m = _mem()
    m.add_pair("kb-old", "旧问题", "答")
    time.sleep(0.01)
    m.add_pair("chat-new", "新问题", "答")
    got = [r["session_id"] for r in m.list_sessions()]
    assert got == ["chat-new", "kb-old"]


def test_list_sessions_carries_kind_and_count():
    m = _mem()
    m.add_pair("agent-local-a", "q1", "a1")
    m.add_pair("agent-local-a", "q2", "a2")
    row = m.list_sessions()[0]
    assert row["kind"] == "agent"
    assert row["message_count"] == 4  # 两轮 × (问+答)
    assert row["updated_at"] is not None


def test_list_sessions_can_filter_by_kind():
    m = _mem()
    m.add_pair("kb-a", "q", "a")
    m.add_pair("chat-b", "q", "a")
    assert [r["session_id"] for r in m.list_sessions(kind="kb")] == ["kb-a"]


def test_ttl_seconds_is_none_for_in_process_backend():
    """进程内后端没有过期概念，ttl_seconds 必须是 None（列表接口据此告诉用户重启就没了）。"""
    assert _mem().ttl_seconds is None


# --- 附属信息（Dify 的 conversation_id 走这儿）---------------------------

def test_meta_roundtrip_and_clear():
    m = _mem()
    assert m.get_meta("agent-dify-a") is None
    m.set_meta("agent-dify-a", "conv-123")
    assert m.get_meta("agent-dify-a") == "conv-123"
    m.add_pair("agent-dify-a", "q", "a")
    m.clear("agent-dify-a")
    assert m.get_meta("agent-dify-a") is None


def test_meta_does_not_show_up_as_a_session():
    """附属信息不能混进会话列表（Redis 版 meta 键与会话键共用前缀，不跳过会多出幽灵会话）。"""
    m = _mem()
    m.add_pair("kb-a", "q", "a")
    m.set_meta("kb-a", "x")
    assert [r["session_id"] for r in m.list_sessions()] == ["kb-a"]


# --- 内容块兼容 -----------------------------------------------------------

def test_content_to_text_handles_content_blocks():
    """`AIMessage.content` 可能是内容块列表而不是 str，要拍平成文本（非 text 块忽略）。"""
    assert content_to_text("纯文本") == "纯文本"
    assert content_to_text([{"type": "text", "text": "块一"}, {"type": "text", "text": "块二"}]) == "块一块二"
    assert content_to_text([{"type": "image_url", "image_url": {}}]) == ""
    assert content_to_text(None) == ""


def test_title_of_prefers_human_message():
    msgs = [AIMessage(content="先有回复"), HumanMessage(content="后有问题")]
    assert title_of(msgs) == "后有问题"
