"""检索结果的来源多样性选择：避免 top-k 被同一个大手册的多个片段占满（不是每源各来一条）。"""

from embkb.retrieval.vectorstore import _diversify_hits


def _hit(source: str, score: float, text: str = "") -> dict:
    return {"source": source, "text": text, "rerank_score": score}


def test_same_source_is_capped_but_result_stays_full():
    hits = [
        _hit("big-manual", 0.99, "a"),
        _hit("big-manual", 0.98, "b"),
        _hit("big-manual", 0.97, "c"),
        _hit("small-guide", 0.80, "d"),
        _hit("small-guide", 0.79, "e"),
        _hit("another-guide", 0.78, "f"),
    ]

    got = _diversify_hits(hits, top_k=5, max_per_source=2)

    assert len(got) == 5
    assert [h["source"] for h in got] == [
        "big-manual",
        "big-manual",
        "small-guide",
        "small-guide",
        "another-guide",
    ]


def test_lower_ranked_different_source_comes_before_third_same_source():
    hits = [
        _hit("manual", 0.99),
        _hit("manual", 0.98),
        _hit("manual", 0.97),
        _hit("guide", 0.50),
    ]

    got = _diversify_hits(hits, top_k=3, max_per_source=2)

    assert [h["source"] for h in got] == ["manual", "manual", "guide"]


def test_missing_source_does_not_crash():
    hits = [
        {"rerank_score": 0.9, "text": "a"},
        {"rerank_score": 0.8, "text": "b"},
    ]

    assert _diversify_hits(hits, top_k=2, max_per_source=1)[0]["text"] == "a"


def test_finish_applies_source_diversity_after_rerank(monkeypatch):
    import embkb.retrieval.vectorstore as vectorstore

    monkeypatch.setattr(
        vectorstore, "rerank", lambda query, payload: [0.9, 0.8, 0.7, 0.6]
    )
    hits = [
        _hit("manual", 0.0, "a"),
        _hit("manual", 0.0, "b"),
        _hit("manual", 0.0, "c"),
        _hit("guide", 0.0, "d"),
    ]
    trace: dict = {}

    got = vectorstore._finish("q", hits, top_k=3, trace=trace)

    assert [h["source"] for h in got] == ["manual", "manual", "guide"]
    assert trace["rerank_applied"] is True
    assert trace["source_diversity_limit"] == 2
    assert trace["source_diversity_unique_sources"] == 2


def test_finish_keeps_diversity_when_rerank_falls_back(monkeypatch):
    import embkb.retrieval.vectorstore as vectorstore

    def fail(query, payload):
        raise RuntimeError("rerank unavailable")

    monkeypatch.setattr(vectorstore, "rerank", fail)
    hits = [
        _hit("manual", 0.9, "a"),
        _hit("manual", 0.8, "b"),
        _hit("manual", 0.7, "c"),
        _hit("guide", 0.6, "d"),
    ]
    trace: dict = {}

    got = vectorstore._finish("q", hits, top_k=3, trace=trace)

    assert [h["source"] for h in got] == ["manual", "manual", "guide"]
    assert trace["rerank_applied"] is False
    assert trace["rerank_fallback_applied"] is True
    assert trace["source_diversity_unique_sources"] == 2


def test_zero_disables_source_cap():
    hits = [
        _hit("manual", 0.99),
        _hit("manual", 0.98),
        _hit("manual", 0.97),
        _hit("guide", 0.50),
    ]

    assert _diversify_hits(hits, top_k=3, max_per_source=0) == hits[:3]
