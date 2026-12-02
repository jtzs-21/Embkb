"""验证入库补偿、活动上传去重与任务租约。"""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from embkb.api import app
from embkb.documents import document_store as store
from embkb.documents.document import Chunk
from embkb.retrieval import vectorstore
from embkb.routers import rag


@pytest.fixture(autouse=True)
def empty_database():
    store.Base.metadata.drop_all(store.engine)
    store.Base.metadata.create_all(store.engine)
    yield


def chunks():
    return [Chunk("parent", "test-L1-0", "", "test-L1-0", 1), Chunk("leaf", "test-L3-0", "test-L1-0", "test-L1-0", 3)]


def test_embedding_failure_never_publishes_parents(monkeypatch):
    def fail(_):
        raise RuntimeError("embedding unavailable")
    monkeypatch.setattr(vectorstore.embedding_model, "embed_documents", fail)
    with pytest.raises(RuntimeError):
        vectorstore.insert_chunks(chunks(), "doc.txt", content_hash="hash")
    assert store.get_parents(["test-L1-0"]) == {}
    assert store.find_by_hash("hash") is None


def test_reindex_updates_metadata_instead_of_inserting_a_duplicate():
    document = store.add_document("doc.txt","same-hash",1)
    store.publish_index("doc.txt",[],2,"same-hash")
    updated = store.find_by_hash("same-hash")
    assert updated["id"] == document["id"]
    assert updated["chunk_count"] == 2


def test_invalid_vector_is_rejected_before_touching_the_collection(monkeypatch):
    touched = []
    monkeypatch.setattr(vectorstore,"get_client",lambda:touched.append(True))
    with pytest.raises(ValueError,match="维度"):
        vectorstore.insert_chunks(chunks(),"doc.txt",vectors=[[0.1]])
    assert not touched


def test_stale_process_cannot_write_after_a_version_switch(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from embkb.core.index_state import StaleIndexError
    monkeypatch.setattr(store,"load_binding",lambda root:SimpleNamespace(sqlite_path=tmp_path / "different.db"))
    with pytest.raises(StaleIndexError): store.add_document("stale.txt","stale-hash",1)
    assert store.find_by_hash("stale-hash") is None


def test_partial_vector_insert_is_cleaned_and_can_retry(monkeypatch):
    vectors = []

    class Client:
        fail = True
        def delete(self, **_):
            vectors.clear()
            return {"delete_count": 0}
        def insert(self, **options):
            vectors.extend(options["data"])
            if self.fail:
                raise RuntimeError("write outcome uncertain")

    client = Client()
    monkeypatch.setattr(vectorstore, "get_client", lambda: client)
    monkeypatch.setattr(vectorstore.embedding_model, "embed_documents", lambda texts: [[0.1] * vectorstore.DIMENSION] * len(texts))
    with pytest.raises(RuntimeError):
        vectorstore.insert_chunks(chunks(), "doc.txt", content_hash="hash")
    assert vectors == []
    assert store.find_by_hash("hash") is None
    client.fail = False
    assert vectorstore.insert_chunks(chunks(), "doc.txt", content_hash="hash") == 1
    assert len(vectors) == 1
    assert store.find_by_hash("hash")["chunk_count"] == 1
    assert store.get_parents(["test-L1-0"])["test-L1-0"]["text"] == "parent"


def test_duplicate_pending_upload_reuses_job_and_one_staged_file(monkeypatch, tmp_path):
    monkeypatch.setattr(rag, "UPLOAD_STAGING_DIR", tmp_path)
    with TestClient(app) as client:
        results = [client.post("/api/rag/upload", files={"file": ("doc.txt", b"same document", "text/plain")}) for _ in range(2)]
        assert all(r.status_code == 200 for r in results)
        assert results[0].json()["job_id"] == results[1].json()["job_id"]
        assert len(list(tmp_path.iterdir())) == 1
        assert len(store.list_jobs()) == 1


def test_same_name_pending_upload_conflicts_atomically(monkeypatch, tmp_path):
    monkeypatch.setattr(rag, "UPLOAD_STAGING_DIR", tmp_path)
    with TestClient(app) as client:
        client.post("/api/rag/upload", files={"file": ("doc.txt", b"first", "text/plain")})
        response = client.post("/api/rag/upload", files={"file": ("doc.txt", b"second", "text/plain")})
    assert response.status_code == 409
    assert len(list(tmp_path.iterdir())) == 1


def test_active_lease_is_not_requeued_and_old_owner_cannot_finish():
    job = store.create_job("doc.txt", "unused", "auto", "hash")
    claimed = store.claim_next_job()
    assert store.requeue_stale_jobs() == 0
    assert store.finish_job(job["id"], 1, "wrong-owner") is False
    with store.SessionLocal.begin() as session:
        session.execute(update(store.IndexJob).where(store.IndexJob.id == job["id"]).values(lease_until=datetime.now() - timedelta(seconds=1)))
    assert store.requeue_stale_jobs() == 1
    reclaimed = store.claim_next_job()
    assert reclaimed["owner"] != claimed["owner"]
    assert store.finish_job(job["id"], 1, claimed["owner"]) is False
    assert store.finish_job(job["id"], 1, reclaimed["owner"]) is True


def test_batch_status_finds_jobs_outside_recent_twenty():
    jobs = [store.create_job(f"doc-{i}.txt", "unused", "auto", f"hash-{i}") for i in range(25)]
    with TestClient(app) as client:
        response = client.get("/api/rag/upload/jobs", params=[("ids", jobs[0]["id"]), ("ids", jobs[-1]["id"])])
    assert {j["id"] for j in response.json()["jobs"]} == {jobs[0]["id"], jobs[-1]["id"]}


def test_clear_does_not_race_active_uploads():
    store.create_job("pending.txt", "unused", "auto", "pending-hash")
    calls = []
    with pytest.raises(ValueError, match="正在入库"):
        store.clear_index(lambda: calls.append(True))
    assert calls == []


def test_failed_vector_delete_keeps_metadata():
    document = store.add_document("doc.txt", "hash", 1)
    def fail(_):
        raise RuntimeError("Milvus unavailable")
    with pytest.raises(RuntimeError):
        store.delete_index(document["id"], fail)
    assert store.find_by_id(document["id"]) is not None
