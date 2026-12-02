"""验证复杂问答判定顺序、重试和消费者取消。"""

import asyncio
import threading
from types import SimpleNamespace

from langchain_core.messages import AIMessageChunk

from embkb.core.steps import StepEmitter
from embkb.rag import agentic_rag as agentic
from embkb.rag import rag
from embkb.rag.grading import EvidenceGrade
from embkb.rag.grading import ComplexityResult
from embkb.retrieval import hyde, vectorstore


def test_complex_refuses_before_generating_and_stops_duplicate_query(monkeypatch):
    calls = []

    async def retrieve(query, top_k, **options):
        calls.append((query, top_k, options["use_hyde"]))
        return [{"text": "irrelevant", "source": "audit"}]

    async def grade(*_, **__):
        return EvidenceGrade(relevance="none", answerability="none", confidence=1)

    async def rewrite(*_):
        return SimpleNamespace(content="对比两种方案")

    async def no_web(*_):
        return {"results": []}

    class NoGeneration:
        async def astream(self, _):
            raise AssertionError("无可用证据时不得调用生成模型")
            yield

    monkeypatch.setattr(agentic, "retrieve", retrieve)
    monkeypatch.setattr(agentic, "grade_evidence", grade)
    monkeypatch.setattr(agentic, "invoke_model", rewrite)
    monkeypatch.setattr(agentic, "TavilySearch", lambda **_: SimpleNamespace(ainvoke=no_web))
    monkeypatch.setattr(agentic, "chat_model", NoGeneration())

    async def run():
        return [e async for e in agentic.ask_agentic_events("对比两种方案", top_k=3, use_hyde=True)]

    events = asyncio.run(run())
    result = events[-1]["result"]
    assert calls == [("对比两种方案", 3, True)]
    assert result["verdict"] == "no_knowledge"
    assert result["hits"] == []
    assert "".join(e.get("content", "") for e in events) == result["answer"]


def test_complex_retries_irrelevant_hits_then_streams_original_question(monkeypatch):
    questions = []
    generated = []

    async def retrieve(query, top_k, **options):
        questions.append(query)
        return [{"text": "wrong" if len(questions) == 1 else "useful", "source": "manual"}]

    async def grade(question, hits, **_):
        relevant = hits[0]["text"] == "useful"
        return EvidenceGrade(relevance="strong" if relevant else "none", answerability="sufficient" if relevant else "none", confidence=1)

    async def rewrite(*_):
        return SimpleNamespace(content="STM32 DMA 中断 配置")

    class Model:
        async def astream(self, messages):
            generated.append(messages[-1].content)
            for part in ["根据资料", "可以配置[1]。"]:
                yield AIMessageChunk(content=part)

    monkeypatch.setattr(agentic, "retrieve", retrieve)
    monkeypatch.setattr(agentic, "grade_evidence", grade)
    monkeypatch.setattr(agentic, "invoke_model", rewrite)
    monkeypatch.setattr(agentic, "chat_model", Model())

    async def run():
        return [e async for e in agentic.ask_agentic_events("STM32 DMA 如何配置", original_question="那它呢？")]

    events = asyncio.run(run())
    assert questions == ["STM32 DMA 如何配置", "STM32 DMA 中断 配置"]
    assert "<问题>\n那它呢？\n</问题>" in generated[0]
    assert len([e for e in events if "content" in e]) == 2
    assert "".join(e.get("content", "") for e in events) == events[-1]["result"]["answer"]
    assert events[-1]["result"]["trace"]["retrieval_attempts"] == 2


def test_greeting_in_technical_question_still_retrieves():
    assert agentic.route_question({"question": "你好，比较 STM32 与 ESP32 的外设差异"}) == "retrieve"


def test_hyde_runs_blocking_retrieval_outside_event_loop(monkeypatch):
    released = threading.Event()
    observed = []

    async def hypothesis(_):
        return "hypothesis"

    def recall(*_, **__):
        observed.append(released.wait(1))
        return []

    monkeypatch.setattr(hyde, "generate_hypothetical_document", hypothesis)
    monkeypatch.setattr(vectorstore, "_hybrid_recall", recall)

    async def run():
        async def heartbeat():
            await asyncio.sleep(0.01)
            released.set()
        await asyncio.gather(vectorstore.search_hybrid_hyde("query"), heartbeat())

    asyncio.run(run())
    assert observed == [True]


def test_closing_retrieval_stream_cancels_its_task(monkeypatch):
    cancelled = []

    async def retrieve(*_, on_stage, **__):
        on_stage("recall", {"recall_count": 1})
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    monkeypatch.setattr(rag, "retrieve", retrieve)

    async def run():
        stream = rag._retrieve_frames("q", 5, StepEmitter(), {})
        await anext(stream)
        await stream.aclose()

    asyncio.run(run())
    assert cancelled == [True]


def test_closing_public_pipeline_closes_nested_retrieval(monkeypatch):
    cancelled = []
    async def classify(_):
        return ComplexityResult(complexity="simple")
    async def retrieve(*_, on_stage, **__):
        on_stage("recall", {"recall_count": 1})
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)
    monkeypatch.setattr(rag, "classify_complexity", classify)
    monkeypatch.setattr(rag, "retrieve", retrieve)
    async def run():
        stream = rag.run_pipeline_events("DMA 的用途是什么")
        async for frame in stream:
            if "召回" in frame.get("step", {}).get("label", ""):
                break
        await stream.aclose()
        assert cancelled == [True]
    asyncio.run(run())


def test_failed_supplement_preserves_earlier_partial_evidence(monkeypatch):
    searches = []
    async def retrieve(query, *_, **__):
        searches.append(query)
        return [{"source": "manual", "text": "已知部分参数"}] if len(searches) == 1 else []
    async def grade(_, hits, **__):
        return EvidenceGrade(relevance="weak" if hits else "none", answerability="partial" if hits else "none", confidence=0.8)
    async def rewrite(*_):
        return SimpleNamespace(content="supplement")
    async def no_web(*_):
        return {"results": []}
    class Model:
        async def astream(self, messages):
            assert "已知部分参数" in messages[-1].content
            yield AIMessageChunk(content="根据已有资料作部分回答[1]。")
    monkeypatch.setattr(agentic, "retrieve", retrieve)
    monkeypatch.setattr(agentic, "grade_evidence", grade)
    monkeypatch.setattr(agentic, "invoke_model", rewrite)
    monkeypatch.setattr(agentic, "TavilySearch", lambda **_: SimpleNamespace(ainvoke=no_web))
    monkeypatch.setattr(agentic, "chat_model", Model())
    async def run():
        return [event async for event in agentic.ask_agentic_events("original")]
    result = asyncio.run(run())[-1]["result"]
    assert searches == ["original", "supplement"]
    assert result["verdict"] == "answer"
    assert result["trace"]["evidence_fallback_applied"] is True
    assert result["trace"]["evidence_relevance"] == "weak"


def test_local_only_route_never_constructs_a_web_tool(monkeypatch):
    async def retrieve(*_,**__): return []
    async def rewrite(*_): return SimpleNamespace(content="original")
    def forbidden(**_): raise AssertionError("本地模式不能联网")
    monkeypatch.setattr(agentic,"retrieve",retrieve)
    monkeypatch.setattr(agentic,"invoke_model",rewrite)
    monkeypatch.setattr(agentic,"TavilySearch",forbidden)
    async def run():
        return [event async for event in agentic.ask_agentic_events("original",allow_web=False)]
    result = asyncio.run(run())[-1]["result"]
    assert result["verdict"] == "no_knowledge"
    assert not result["web_used"]
