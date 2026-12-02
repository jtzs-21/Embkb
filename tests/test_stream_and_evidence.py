"""验证流式重试、证据身份和评测口径。"""

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessageChunk
from openai import APITimeoutError

from embkb.llm import client
from embkb.rag.evidence import CitationRegistry, pack_evidence
from embkb.eval.showcase import ndcg


def test_stream_retries_only_before_first_token(monkeypatch):
    calls = []

    class Model:
        async def astream(self, _):
            calls.append(True)
            if len(calls) == 1:
                raise APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))
            yield AIMessageChunk(content="first")
            raise APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))

    async def no_wait(_):
        pass

    monkeypatch.setattr(client.asyncio, "sleep", no_wait)
    parts = []
    async def run():
        with pytest.raises(APITimeoutError):
            async for token in client.stream_tokens(Model(), []):
                parts.append(token)

    asyncio.run(run())
    assert calls == [True, True]
    assert parts == ["first"]


def test_failed_stream_does_not_store_partial_answer(monkeypatch):
    saved = []
    class Model:
        async def astream(self, _):
            yield AIMessageChunk(content="partial")
            raise RuntimeError("disconnected")
    monkeypatch.setattr(client, "chat_model", Model())
    monkeypatch.setattr(client, "memory", SimpleNamespace(get_history=lambda _: [], add_pair=lambda *args: saved.append(args)))
    async def run():
        with pytest.raises(RuntimeError):
            async for _ in client.stream_chat_with_memory("test", "question"):
                pass
    asyncio.run(run())
    assert saved == []


def test_evidence_pack_returns_exact_truncated_body_and_stable_ids():
    hit = {"source": "manual）special", "text": "x" * 200, "citation_id": 8}
    pack = pack_evidence([hit], per_doc_budget=50)
    assert pack.text == "[8]（来源:manual）special）" + pack.documents[0]["text"]
    assert len(pack.documents[0]["text"]) == 50
    assert pack_evidence(list(pack.documents), per_doc_budget=50).text == pack.text


def test_registry_preserves_reference_identity_between_tool_calls():
    registry = CitationRegistry()
    a = {"source": "a", "chunk_id": "a-1", "text": "alpha"}
    b = {"source": "b", "chunk_id": "b-1", "text": "beta"}
    first = registry.pack([a])
    second = registry.pack([b, a])
    assert [h["citation_id"] for h in first.documents] == [1]
    assert [h["citation_id"] for h in second.documents] == [2, 1]
    assert "[2]（来源:b）beta" in second.text


def test_page_provenance_is_kept_in_prompt_and_returned_body_without_header_leak():
    pack = pack_evidence([{"source":"manual.pdf","text":"字段说明","page_start":12,"page_end":13}])
    assert "物理第12-13页" in pack.text
    assert pack.documents[0]["text"] == "字段说明"
    assert pack.documents[0]["page_end"] == 13


def test_ndcg_penalizes_missing_gold_and_repeated_sources():
    assert ndcg([{"source": "a"}, {"source": "wrong"}], {"a", "b"}, 2) == pytest.approx(0.6131471928)
    assert ndcg([{"source": "a"}, {"source": "a"}], {"a", "b"}, 2) == pytest.approx(0.6131471928)
