"""重排复用不得污染调用方或接受缺失文档的伪零分。"""

from types import SimpleNamespace

import pytest

from embkb.core import reranker


def test_repeated_rerank_reuses_provider_result_and_returns_a_copy(monkeypatch):
    calls = []
    def call(*args):
        calls.append(True)
        return SimpleNamespace(output=SimpleNamespace(results=[{"index":0,"relevance_score":0.8},{"index":1,"relevance_score":0.2}]))
    monkeypatch.setattr(reranker,"_call",call)
    reranker._cached_rerank.cache_clear()
    try:
        scores = reranker.rerank("test","model","q",["a","b"])
        scores[0] = 99
        assert reranker.rerank("test","model","q",["a","b"]) == [0.8,0.2]
        assert len(calls)==1
        reranker.rerank("test","another","q",["a","b"])
        assert len(calls)==2
    finally:
        reranker._cached_rerank.cache_clear()


def test_duplicate_indexes_are_not_counted_as_a_complete_ranking(monkeypatch):
    result = SimpleNamespace(output=SimpleNamespace(results=[{"index":0,"relevance_score":0.8},{"index":0,"relevance_score":0.2}]))
    monkeypatch.setattr(reranker,"_call",lambda *args:result)
    reranker._cached_rerank.cache_clear()
    with pytest.raises(RuntimeError,match="重复索引"):
        reranker.rerank("test","broken","q",["a","b"])
