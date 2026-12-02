"""通过真实路由和图验证公开问答、会话与结果协议。"""

from types import SimpleNamespace

import json
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessageChunk

from embkb.api import app
from embkb.rag import agentic_rag as agentic
from embkb.rag import rag
from embkb.rag.grading import ComplexityResult, EvidenceGrade
from embkb.llm.memory import memory


@pytest.mark.parametrize("complexity", ["simple", "complex"])
def test_public_stream_matches_result_and_saved_history(monkeypatch, complexity):
    async def classify(_):
        return ComplexityResult(complexity=complexity)
    async def retrieve(*_, on_stage=None, **__):
        if on_stage:
            on_stage("recall", {"recall_count": 1})
        return [{"source": "manual", "text": "滤网寿命6个月。", "score": 0.9}]
    async def grade(*_, **__):
        return EvidenceGrade(relevance="strong", answerability="sufficient", confidence=1)
    class Model:
        async def astream(self, _):
            yield AIMessageChunk(content="滤网寿命")
            yield AIMessageChunk(content="6个月[1]。")
    monkeypatch.setattr(rag, "classify_complexity", classify)
    for module in [rag, agentic]:
        monkeypatch.setattr(module, "retrieve", retrieve)
        monkeypatch.setattr(module, "grade_evidence", grade)
        monkeypatch.setattr(module, "chat_model", Model())
    session = "kb-api-contract-" + complexity
    memory.clear(session)
    with TestClient(app) as client:
        response = client.post("/api/rag/ask/stream", json={"question": "滤网寿命是多少", "session_id": session})
        frames = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
        assert not any("error" in frame for frame in frames)
        result = frames[-1]["result"]
        answer = "".join(frame.get("content", "") for frame in frames)
        assert answer == result["answer"] == "滤网寿命6个月[1]。"
        assert result["citations"][0]["citation_id"] == 1
        assert result["trace"]["first_answer_ms"] >= 0
        history = client.get("/api/chat/sessions/" + session).json()["messages"]
        assert history[-1]["text"] == answer
        assert history[0] == {"role": "user", "text": "滤网寿命是多少"}
        assert history[-1]["replay"] == {
            "citations": result["citations"],
            "steps": [frame["step"] for frame in frames if "step" in frame],
            "trace": result["trace"],
            "verdict": result["verdict"],
        }
    memory.clear(session)


@pytest.mark.parametrize("endpoint", ["/api/rag/ask/stream", "/api/rag/ask", "/api/rag/ask_smart"])
def test_clarification_skips_retrieval_and_resumes_after_context_is_supplied(monkeypatch, endpoint):
    classifications = []
    retrieved = []
    question = "这个屏幕应该怎么接？"
    followup = "请提供显示屏型号和接口引脚标识，可以补充这些信息吗？"
    resolved = "SSD1306 I2C 显示屏的 SDA 和 SCL 应如何连接？"

    async def classify(query):
        classifications.append(query)
        if len(classifications) == 1:
            return ComplexityResult(complexity="complex", needs_clarification=True,
                                    missing_information=["显示屏型号", "接口引脚标识"], clarification_question=followup)
        return ComplexityResult(complexity="simple")

    async def condense(query, history):
        assert [message.content for message in history] == [question, followup]
        assert query == "SSD1306，四个脚标着 GND VCC SCL SDA"
        return resolved

    async def retrieve(query, *_, **__):
        retrieved.append(query)
        return [{"source":"display.md", "text":"该屏幕使用SDA数据线和SCL时钟线。"}]

    async def grade(*_):
        return EvidenceGrade(relevance="strong", answerability="sufficient")

    class Model:
        async def astream(self, messages):
            assert "SSD1306" in messages[-1].content
            yield AIMessageChunk(content="使用SDA和SCL连接对应的I2C引脚[1]。")

    monkeypatch.setattr(rag, "classify_complexity", classify)
    monkeypatch.setattr(rag, "condense_question", condense)
    monkeypatch.setattr(rag, "retrieve", retrieve)
    monkeypatch.setattr(rag, "grade_evidence", grade)
    monkeypatch.setattr(rag, "chat_model", Model())
    session = "kb-clarification-contract"
    memory.clear(session)
    try:
        with TestClient(app) as client:
            response = client.post(endpoint, json={"question":question,"session_id":session})
            assert response.status_code == 200
            if endpoint.endswith("/stream"):
                frames = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
                result = frames[-1]["result"]
                assert "".join(frame.get("content", "") for frame in frames) == result["answer"]
            else:
                result = response.json()
            assert result["answer"] == followup
            assert result["verdict"] == "clarify"
            assert not result["citations"]
            assert result["trace"]["missing_information"] == ["显示屏型号", "接口引脚标识"]
            assert not retrieved
            assert memory.get_history(session)[-1].content == followup

            response = client.post("/api/rag/ask", json={"question":"SSD1306，四个脚标着 GND VCC SCL SDA","session_id":session})
            assert response.status_code == 200
            assert response.json()["verdict"] == "answer"
            assert retrieved == [resolved]
            assert len(memory.get_history(session)) == 4
    finally:
        memory.clear(session)
