"""API 层集成测试：用 TestClient 在进程内验证全局异常处理器的统一错误格式（只测 404/400/422 错误路径，不调大模型）。"""

from fastapi.testclient import TestClient

from embkb.api import app

client = TestClient(app)


def test_404_returns_unified_format():
    r = client.get("/api/not/exist")
    assert r.status_code == 404
    assert r.json() == {
        "success": False,
        "code": 404,
        "message": "Not Found",
        "detail": None,
    }


def test_upload_unsupported_type_returns_400():
    r = client.post(
        "/api/rag/upload",
        files={"file": ("a.zip", b"not a document", "application/zip")},
    )
    assert r.status_code == 400
    body = r.json()
    assert body["success"] is False
    assert body["code"] == 400


def test_missing_field_returns_422():
    r = client.post("/api/chat/invoke", json={"message": "缺 session_id"})
    assert r.status_code == 422
    body = r.json()
    assert body["success"] is False
    assert body["code"] == 422
    assert "detail" in body  # 422 要带字段错误细节


def test_upload_same_name_different_content_returns_409():
    """同名不同内容必须在门口 409 拒掉（chunk id 只由文件名算，放进来必撞 id）；按 basename 判冲突，落盘前抛。"""
    from embkb.documents import document_store

    created = document_store.add_document(
        "测试目录/同名冲突测试.txt", "预置文档的哈希(与上传内容必不相同)", 1
    )
    try:
        r = client.post(
            "/api/rag/upload",
            files={"file": ("同名冲突测试.txt", b"totally different content", "text/plain")},
        )
        assert r.status_code == 409
        body = r.json()
        assert body["success"] is False
        assert "同名" in body["message"]
    finally:
        document_store.delete_document(created["id"])
