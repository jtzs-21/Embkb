"""记录可复用候选的模型与检索实现身份。"""

import hashlib
from pathlib import Path

from embkb.eval.dataset import fingerprint


def retrieval_signature() -> dict:
    """只记录公开模型标识和代码哈希，不记录密钥。"""
    from embkb.config import settings
    from embkb.documents import document_store
    root = Path(__file__).resolve().parents[1]
    files = [*sorted((root / "retrieval").glob("*.py")), root / "core/embedding.py", root / "core/reranker.py", root / "llm/client.py",
             root / "documents/document_store.py",root / "core/index_state.py"]
    result = {
        "models":{"embedding":settings.embedding_model,"rerank":settings.rerank_model,"chat":settings.deepseek_model},
        "dimension":settings.embedding_dimension, "database":settings.milvus_database,
        "provider_fingerprints":{"embedding":hashlib.sha256(settings.embedding_base_url.encode()).hexdigest(),"chat":hashlib.sha256(settings.deepseek_base_url.encode()).hexdigest()},
        "collection":settings.milvus_collection,
        "index_generation":settings.index_generation,
        "catalog_fingerprint":fingerprint(sorted((row["filename"],row["content_hash"],row["chunk_count"]) for row in document_store.list_documents())),
        "source_hashes":{path.relative_to(root).as_posix():hashlib.sha256(path.read_bytes()).hexdigest() for path in files},
        "recall_n":20, "top_k":20, "auto_merge":True, "max_per_source":2,
    }
    result["fingerprint"] = fingerprint(result)
    return result


def pipeline_signature(top_k: int = 5) -> dict:
    """补充正式问答、前置规划和证据预算的源码身份，避免只给检索部分签名。"""
    root = Path(__file__).resolve().parents[1]
    from embkb.config import settings
    files = [*sorted((root / "rag").glob("*.py")), root / "core/memory.py", root / "core/steps.py", root / "llm/memory.py",
             root / "core/concurrency.py",root / "core/telemetry.py",root / "core/provider_errors.py",root / "core/caching.py",root / "config.py"]
    result = {
        "retrieval_fingerprint": retrieval_signature()["fingerprint"],
        "top_k": top_k, "entry": "run_pipeline_events",
        "limits":{"rag":settings.max_concurrent_rag_requests,"model":settings.max_concurrent_model_requests,
                  "rag_queue_timeout":settings.rag_queue_timeout_seconds,"model_queue_timeout":settings.model_queue_timeout_seconds},
        "source_hashes": {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in files},
    }
    result["fingerprint"] = fingerprint(result)
    return result
