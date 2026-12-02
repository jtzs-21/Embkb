"""CAN 专题的型号边界、证据和会话回放。"""

import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessageChunk

from embkb.api import app
from embkb.llm.memory import memory
from embkb.rag import rag
from embkb.rag.stm32_can import CAN_PACK_VERSION, CAN_SCOPE, RM0008_REVISION, RM0008_URL


@pytest.mark.parametrize(("question", "verdict", "topic", "page"), [
    ("STM32F105 的 CAN 滤波怎么配？", "no_knowledge", "other_device", None),
    ("F103CBT6 的 CAN 滤波怎么配？", "no_knowledge", "other_device", None),
    ("STM32F103C8T6 的 CAN 怎么启用 CAN FD？", "answer", "can_fd", 542),
    ("STM32F103C8T6 的 CAN 为什么收不到帧？", "clarify", "reception", 551),
    ("FreeRTOS 的任务优先级怎么设置？", "no_knowledge", "outside_pack", None),
    ("STM32F103C8T6 的串口波特率怎么配？", "no_knowledge", "outside_pack", None),
])
def test_scope_decisions_use_verified_manual_pages(question, verdict, topic, page):
    response = TestClient(app).post("/api/rag/ask", json={"question": question, "scope": CAN_SCOPE})
    assert response.status_code == 200
    result = response.json()
    assert result["verdict"] == verdict
    assert result["trace"]["topic"] == topic
    assert result["trace"]["usage"].get("web_requests", 0) == 0
    if page:
        citation, = result["citations"]
        assert citation["citation_id"] == 1
        assert citation["source_revision"] == RM0008_REVISION
        assert citation["source_url"] == f"{RM0008_URL}#page={page}"
        assert "[1]" in result["answer"]
    else:
        assert result["citations"] == []


def test_timing_includes_math_and_register_encoding(monkeypatch):
    class Model:
        async def astream(self, messages):
            context = messages[-1].content
            assert "采样点比例" in context
            assert "偏移为 0x1C" in context
            yield AIMessageChunk(content="BRP 的寄存器字段值等于分频数减 1[1][2]。")

    monkeypatch.setattr(rag, "chat_model", Model())
    result = TestClient(app).post("/api/rag/ask_smart", json={
        "question": "CAN 位时序的采样点怎么算，BRP、TS1 和 TS2 怎么编码？",
        "scope": CAN_SCOPE,
    }).json()
    assert result["verdict"] == "answer"
    assert [citation["page_start"] for citation in result["citations"]] == [558, 571]


def test_follow_up_replays_each_turns_evidence(monkeypatch):
    monkeypatch.setattr(rag, "chat_model", None)
    session_id = "kb-can-replay-test"
    params = {"scope": CAN_SCOPE, "session_id": session_id}
    client = TestClient(app)
    try:
        first = client.post("/api/rag/ask", json={**params, "question": "CAN 为什么收不到帧？"}).json()
        assert first["verdict"] == "clarify"
        streamed = client.post("/api/rag/ask/stream", json={**params, "question": "FIFO0 = 0，环回通过。"})
        frames = [json.loads(line[5:]) for line in streamed.text.splitlines() if line.startswith("data:")]
        result = frames[-1]["result"]
        assert result["verdict"] == "answer"
        assert "CAN_MSR.INAK" in result["answer"]
        assert "CAN_FMR.FINIT" in result["answer"]
        assert "CAN_MSR.FINIT" not in result["answer"]
        detail = client.get(f"/api/chat/sessions/{session_id}").json()
        first_replay = detail["messages"][1]["replay"]
        replay = detail["messages"][3]["replay"]
        assert first_replay["citations"] == first["citations"]
        assert replay["citations"] == result["citations"]
        assert replay["steps"] == [frame["step"] for frame in frames if "step" in frame]
        assert replay["trace"]["scope_version"] == CAN_PACK_VERSION
        assert replay["citations"][1]["source_url"] == f"{RM0008_URL}#page=548"
    finally:
        memory.clear(session_id)


def test_pending_fifo_has_a_grounded_next_step_and_respects_top_k():
    result = TestClient(app).post("/api/rag/ask", json={
        "question": "CAN FIFO0 的 FMP = 2，环回成功但是没有收到回调",
        "scope": CAN_SCOPE,
        "top_k": 1,
    }).json()
    assert "已有帧进入" in result["answer"]
    assert "FMPIE" in result["answer"]
    assert "[2]" not in result["answer"]
    assert [citation["page_start"] for citation in result["citations"]] == [551]


def test_chip_pack_exposes_versions_and_decodes_svd_fields():
    client = TestClient(app)
    pack = client.get("/api/rag/can/chip").json()
    assert pack["device"] == "STM32F103C8T6"
    assert {doc["kind"] for doc in pack["documents"]} == {"reference", "datasheet", "errata", "svd"}
    assert pack["silicon_revisions"]["0x2001"] == "Z"
    data = client.get("/api/rag/can/register", params={"name": "CAN1->BTR", "field": "brp", "value": 0x50008}).json()
    assert data["reset"] == "0x01230000"
    assert data["fields"] == [{"name": "BRP", "bit": 0, "width": 10, "reset": 0, "value": 8}]
    assert data["source"]["source_url"].endswith("#page=571")
    assert client.get("/api/rag/can/register", params={"name": "CAN_MSR", "field": "FINIT"}).status_code == 404


def test_exact_register_question_bypasses_model_and_replays_errata(monkeypatch):
    monkeypatch.setattr(rag, "chat_model", None)
    session_id = "kb-chip-exact-test"
    client = TestClient(app)
    try:
        result = client.post("/api/rag/ask", json={
            "question": "CAN_MCR 的 TTCM 在第几位？", "scope": CAN_SCOPE, "session_id": session_id,
        }).json()
        assert "位 **7**" in result["answer"]
        assert "ES096" in result["answer"]
        assert [citation["page_start"] for citation in result["citations"]] == [562, 23]
        detail = client.get(f"/api/chat/sessions/{session_id}").json()
        assert detail["messages"][1]["replay"]["citations"] == result["citations"]
        limited = client.post("/api/rag/ask", json={
            "question": "CAN_MCR.TTCM 在第几位？", "scope": CAN_SCOPE, "top_k": 1,
        }).json()
        assert "位 **7**" in limited["answer"]
        assert [citation["page_start"] for citation in limited["citations"]] == [562]
    finally:
        memory.clear(session_id)
