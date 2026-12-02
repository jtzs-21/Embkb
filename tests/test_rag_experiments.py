import json

from fastapi.testclient import TestClient

from embkb.api import app
from embkb.routers import experiments


def test_ab_reuses_inputs_and_records_coverage_without_inventing_grades(monkeypatch):
    calls = []
    client = TestClient(app)
    cases = client.get("/api/rag/experiments/cases").json()
    selected = cases["cases"][0]

    async def retrieve(method, query, k, *, trace):
        calls.append((method, query, k))
        trace["retrieval_mode"] = method
        return [{"source": "sample.md", "text": method + " retrieved evidence"}]

    async def generate(case, hits, started):
        assert case["question"] == selected["question"]
        return {"answer": hits[0]["text"], "hits": hits, "verdict": "answer", "first_answer_ms": 23}

    async def grade(model, schema, messages):
        payload = json.loads(messages[-1].content)
        assert payload["question"] == selected["question"]
        return schema(facts=[{"number": 1, "status": "covered"}, {"number": 999, "status": "covered"}])

    monkeypatch.setattr(experiments, "retrieve", retrieve)
    monkeypatch.setattr(experiments, "run_grounded_answer", generate)
    monkeypatch.setattr(experiments, "invoke_structured", grade)
    response = client.post("/api/rag/experiments/compare", json={"case_id": selected["id"], "variant": "bm25", "top_k": 4})
    assert response.status_code == 200, response.text
    report = response.json()
    assert calls == [("hybrid", report["query"], 4), ("bm25", report["query"], 4)]
    for arm in (report["baseline"], report["variant"]):
        assert arm["first_answer_ms"] == 23
        assert len(arm["retrieved"]) == len(arm["evidence"]) == 1
        assert arm["fact_coverage"]["covered"] == arm["fact_coverage"]["graded"] == 1
    assert client.post("/api/rag/experiments/compare", json={"case_id": "unknown", "variant": "bm25"}).status_code == 404
