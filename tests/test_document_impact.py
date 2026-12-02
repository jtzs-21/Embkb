import pymupdf
from fastapi.testclient import TestClient

from embkb.api import app
from embkb.eval.document_impact import changes_between, load_version
from embkb.llm.memory import memory
from embkb.routers import impact

BASELINE = b"# CAN_BTR\nReset value 0x0123 0000.\n# CAN_FMR\nBit 0 FINIT.\n"
CANDIDATE = b"# CAN_BTR\nReset value 0x0123 0000. Updated register note.\n# CAN_FMR\nBit 0 FINIT.\n"
SOURCE = {"source": "ST RM0008", "baseline_revision": "RM0008 Rev 9"}


def _pdf(*texts):
    with pymupdf.open() as doc:
        for text in texts:
            doc.new_page().insert_text((50, 60), text)
        return doc.tobytes()


def test_pdf_insert_does_not_report_unchanged_shifted_pages():
    before = load_version("old.pdf", _pdf("first", "second", "third"))
    after = load_version("new.pdf", _pdf("first", "inserted", "second", "third"))
    change, = changes_between(before, after)
    assert change["kind"] == "insert"
    assert not change["before"] and change["after"][0].start == 2


def test_impact_matches_citations_and_reruns_against_same_candidate(monkeypatch):
    client = TestClient(app)
    session = "kb-impact-test"

    async def answer(case, hits, started):
        assert case["id"] == "can-btr-reset"
        assert any("Updated register note" in hit["text"] for hit in hits)
        return {"answer": "0x01230000[1]。", "hits": hits, "verdict": "answer", "first_answer_ms": 1}

    async def judge(case, result):
        return {"answer_correct": True}

    monkeypatch.setattr(impact, "run_grounded_answer", answer)
    monkeypatch.setattr(impact, "judge_answer", judge)
    try:
        earlier = client.post("/api/rag/ask", json={"question": "CAN_BTR", "scope": "stm32f103c8t6-can", "session_id": session})
        assert earlier.status_code == 200
        compared = client.post("/api/rag/impact/compare", data=SOURCE, files={
            "baseline": ("old.md", BASELINE), "candidate": ("new.md", CANDIDATE),
        })
        assert compared.status_code == 200, compared.text
        report = compared.json()
        change, = report["changes"]
        assert change["before"][0]["title"] == "CAN_BTR"
        assert [item["id"] for item in report["cases"]] == ["can-btr-reset"]
        assert any(item["change_ids"] == [change["id"]] for item in report["history"])
        fields = {"source": SOURCE["source"], "case_id": "can-btr-reset", "candidate_sha256": report["candidate"]["sha256"]}
        invalid = client.post("/api/rag/impact/rerun", data=fields, files={"candidate": ("new.md", BASELINE)})
        assert invalid.status_code == 409
        rerun = client.post("/api/rag/impact/rerun", data=fields, files={"candidate": ("new.md", CANDIDATE)}).json()
        assert rerun["judgment"]["answer_correct"] is True
        assert rerun["mode"] == "candidate_document"
    finally:
        memory.clear(session)
