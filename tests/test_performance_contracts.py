"""验证缓存、RPC 数量和分预算证据摘要。"""

import asyncio
from types import SimpleNamespace

import pytest

from embkb.core.embedding import AliyunEmbeddings
from embkb.rag.grading import _grade_context
from embkb.retrieval import vectorstore


def test_repeated_query_reuses_vector_and_returns_a_copy(monkeypatch):
    embedding = AliyunEmbeddings("test", "https://example.invalid/v1", "model")
    calls = []
    def embed(texts):
        calls.append(texts)
        return [[0.1, 0.2]]
    monkeypatch.setattr(embedding, "_embed", embed)
    try:
        first = embedding.embed_query("STM32F103")
        first[0] = 999
        assert embedding.embed_query("STM32F103") == [0.1, 0.2]
        assert len(calls) == 1
        embedding.model = "new-model"
        embedding.embed_query("STM32F103")
        assert len(calls) == 2
        assert embedding.client.max_retries == 0
        assert embedding.client.timeout == 20
    finally:
        embedding.client.close()
        embedding._query_vector.cache_clear()


def test_warm_hybrid_search_uses_one_rpc_and_diagnostics_are_opt_in(monkeypatch):
    calls = []
    class Client:
        def has_collection(self, **_):
            calls.append("has_collection")
            return True
        def hybrid_search(self, **_):
            calls.append("hybrid")
            return [[{"entity": {"id": 1, "text": "chunk"}}]]
        def search(self, **_):
            calls.append("dense")
            return [[{"entity": {"text": "chunk"}, "distance": 0.8}]]
    client = Client()
    monkeypatch.setattr(vectorstore, "_client", client)
    monkeypatch.setattr(vectorstore, "_ready_client", None)
    monkeypatch.setattr(vectorstore.embedding_model, "embed_query", lambda _: [0.1])
    vectorstore._hybrid_recall("q", 5)
    assert calls == ["has_collection", "hybrid"]
    calls.clear()
    hits = vectorstore._hybrid_recall("q", 5)
    assert calls == ["hybrid"]
    assert hits[0]["score"] is None
    calls.clear()
    hits = vectorstore._hybrid_recall("q", 5, include_scores=True)
    assert calls == ["hybrid", "dense"]
    assert hits[0]["score"] == 0.8


@pytest.mark.parametrize("budget,per_doc_budget", [(1200,400),(4800,1200)])
def test_grader_sees_later_documents_and_middle_of_long_parent(budget, per_doc_budget):
    hits = [{"source": f"manual-{i}", "text": "background " * 200} for i in range(5)]
    hits[4]["text"] = "unrelated " * 100 + "CAN 数据段最多为8个字节。" + "unrelated " * 100
    text = _grade_context(hits, budget=budget, per_doc_budget=per_doc_budget, question="CAN 数据段最多多少字节？")
    assert len(text) <= budget
    assert "manual-4" in text
    assert "8个字节" in text


def test_multimodal_renderer_is_lazy_and_reuses_client(monkeypatch):
    import fitz
    from embkb.documents import multimodal

    document = fitz.open()
    document.new_page()
    document.new_page()
    content = document.tobytes()
    document.close()
    images = multimodal.pdf_to_images(content, dpi=20)
    assert iter(images) is images
    image, mime = next(images)
    assert mime == "image/png" and image.startswith(b"\x89PNG")
    images.close()
    used = []
    class Client:
        def __enter__(self): return self
        def __exit__(self, *_): pass
    shared = Client()
    monkeypatch.setattr(multimodal, "_client", lambda: shared)
    monkeypatch.setattr(multimodal, "describe_image", lambda *_, client: used.append(client) or "text")
    assert len(multimodal.describe_pdf_pages(content)) == 2
    assert used == [shared, shared]
