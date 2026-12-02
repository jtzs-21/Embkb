"""可续跑的影子索引构建、校验、原子激活与回滚。旧集合和旧SQLite均保留。"""

import argparse
from array import array
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[3]


def state_signature(path: Path, *, include_pages: bool = True) -> str:
    digest = hashlib.sha256()
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as connection:
        connection.execute("BEGIN")
        for table in ["documents","parent_chunks","index_jobs"]:
            digest.update(table.encode())
            columns = [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
            if not include_pages and table=="parent_chunks": columns = [name for name in columns if name not in {"page_start","page_end"}]
            projection = ",".join(columns)
            for row in connection.execute(f"SELECT {projection} FROM {table} ORDER BY 1"):
                digest.update(json.dumps(row,ensure_ascii=False,separators=(",",":"),default=str).encode())
    return digest.hexdigest()


def no_active_jobs(path: Path) -> None:
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as connection:
        if connection.execute("SELECT count(*) FROM index_jobs WHERE status IN ('pending','running')").fetchone()[0]:
            raise ValueError("有待处理或运行中的入库任务，禁止切换索引")


def profile(settings) -> dict:
    from embkb.core.index_state import embedding_profile
    return embedding_profile(settings.embedding_model,settings.embedding_dimension,settings.embedding_base_url)


def save(path, data):
    from embkb.core.index_state import atomic_json
    atomic_json(path,data)


def plan(name: str) -> None:
    from embkb.config import settings
    from embkb.core.index_state import active_binding
    from embkb.core.paths import DATA_DIR
    from embkb.eval.dataset import corpus_manifest
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,48}",name):
        raise ValueError("版本名仅允许字母、数字和下划线")
    binding = active_binding()
    source = binding.sqlite_path.resolve()
    no_active_jobs(source)
    directory = DATA_DIR.resolve() / "index_versions" / name
    directory.mkdir(parents=True,exist_ok=False)
    with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as original, closing(sqlite3.connect(directory / "knowledge.db")) as copy:
        original.backup(copy)
    manifest = {
        "schema_version":2,"generation":name,"root":str(DATA_DIR.resolve()),"directory":str(directory),
        "database":settings.milvus_database,"collection":f"documents_v_{name}","embedding_profile":profile(settings),
        "source_collection":settings.milvus_collection,"source_sqlite":str(source),"source_generation":binding.generation,
        "base_signature":state_signature(directory / "knowledge.db",include_pages=False),"corpus":corpus_manifest(),
        "parser_sha256":hashlib.sha256((ROOT / "src/embkb/documents/document.py").read_bytes()).hexdigest(),
        "created_at":datetime.now(timezone.utc).isoformat(),"status":"planned","cloned":[],"rebuilt":[],"preserved_multimodal":[],"errors":{},
    }
    save(directory / "manifest.json",manifest)
    print(directory / "manifest.json",flush=True)


class EmbeddingCache:
    def __init__(self,path,model,dimension,workers,tokens_per_minute=90000):
        self.connection = sqlite3.connect(path)
        self.connection.execute("CREATE TABLE IF NOT EXISTS vectors (hash TEXT PRIMARY KEY, vector BLOB NOT NULL)")
        self.model, self.dimension, self.workers = model,dimension,workers
        self.stats = {"cache_hits":0,"new_texts":0,"successful_batches":0,"characters":0}
        self.pacer = TokenPacer(tokens_per_minute)

    def request(self,batch):
        from embkb.core.provider_errors import is_allocation_throttle
        for attempt in range(5):
            self.pacer.wait(batch)
            try:
                return self.model.embed_documents(batch)
            except Exception as exc:
                if not is_allocation_throttle(exc) or attempt==4: raise
                self.pacer.defer(30)
                print(json.dumps({"status":"token_rate_backoff","seconds":30,"tokens_per_minute":self.pacer.rate}),flush=True)

    def put(self,text,vector):
        if len(vector) != self.dimension or any(not math.isfinite(value) for value in vector):
            raise ValueError("嵌入向量的维度或数值无效")
        self.connection.execute("INSERT OR IGNORE INTO vectors VALUES (?,?)",(hashlib.sha256(text.encode()).hexdigest(),array('f',vector).tobytes()))

    def embed(self,texts):
        keys = [hashlib.sha256(text.encode()).hexdigest() for text in texts]
        found = {}
        for offset in range(0,len(keys),400):
            batch = keys[offset:offset+400]
            sql = "SELECT hash,vector FROM vectors WHERE hash IN ("+",".join("?" for _ in batch)+")"
            for key,raw in self.connection.execute(sql,batch):
                vector = array('f')
                vector.frombytes(raw)
                found[key] = list(vector)
        self.stats["cache_hits"] += sum(key in found for key in keys)
        missing = list(dict.fromkeys(text for text,key in zip(texts,keys) if key not in found))
        batches = iter([missing[offset:offset+10] for offset in range(0,len(missing),10)])
        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            pending = {}
            def submit():
                batch = next(batches,None)
                if batch:
                    pending[executor.submit(self.request,batch)] = batch
            for _ in range(self.workers): submit()
            try:
                while pending:
                    complete,_ = wait(pending,return_when=FIRST_COMPLETED)
                    for future in complete:
                        batch = pending.pop(future)
                        vectors = future.result()
                        if len(vectors) != len(batch): raise ValueError("嵌入返回条数不符")
                        for text,vector in zip(batch,vectors):
                            self.put(text,vector)
                            found[hashlib.sha256(text.encode()).hexdigest()] = vector
                        self.connection.commit()
                        self.stats["successful_batches"] += 1
                        self.stats["new_texts"] += len(batch)
                        self.stats["characters"] += sum(map(len,batch))
                        submit()
            except BaseException:
                for future in pending: future.cancel()
                raise
        return [found[key] for key in keys]


class TokenPacer:
    """用保守字符估算均匀发送批次；实际限流时降低速率并共同冷却。"""
    def __init__(self,rate):
        self.rate,self.next,self.blocked = rate,0.0,0.0
        self.lock = threading.Lock()

    def wait(self,batch):
        characters = "".join(batch)
        non_ascii = sum(ord(char)>127 for char in characters)
        tokens = max(1,int(1.25*(non_ascii+(len(characters)-non_ascii)/4)))
        with self.lock:
            target = max(time.monotonic(),self.next,self.blocked)
            self.next = target + tokens*60/self.rate
        while True:
            with self.lock: delay = max(target,self.blocked)-time.monotonic()
            if delay<=0: return
            time.sleep(min(delay,1))

    def defer(self,seconds):
        with self.lock:
            if time.monotonic() >= self.blocked:
                self.rate = max(10000,self.rate//2)
            self.blocked = max(self.blocked,time.monotonic()+seconds)


def build(path: Path, manifest: dict, workers: int, tokens_per_minute: int = 90000, refresh_multimodal: bool = False,
          reparse_all: bool = False, keep_extra: bool = False) -> None:
    from pymilvus import MilvusClient
    from embkb.config import settings
    from embkb.documents import document_store
    from embkb.documents.document import ScannedPdfError, load_and_split_document, load_document_chunks
    from embkb.retrieval import vectorstore
    from embkb.core.index_state import load_binding
    if profile(settings) != manifest["embedding_profile"]:
        raise ValueError("构建模型或服务已经变化")
    # 记录构建口径：verify 要按同样的口径校验文档集合，环境变量改不了这个结论。
    manifest["reparse_all"] = reparse_all
    manifest["keep_extra"] = keep_extra
    parser_hash = hashlib.sha256((ROOT / "src/embkb/documents/document.py").read_bytes()).hexdigest()
    completed = set(manifest["rebuilt"]+manifest["preserved_multimodal"])
    native_complete = all(not item["doc_id"].endswith(".pdf") or item["doc_id"] in completed for item in manifest["corpus"]["documents"])
    if parser_hash != manifest["parser_sha256"] and not (refresh_multimodal and native_complete):
        raise ValueError("解析器已经变化，请另建索引版本")
    if load_binding(Path(manifest["root"])).collection == manifest["collection"]:
        raise ValueError("禁止在已激活集合上重建")
    client = MilvusClient(settings.milvus_url,timeout=30)
    client.use_database(db_name=manifest["database"])
    if not client.has_collection(collection_name=manifest["source_collection"]):
        raise ValueError("原集合不存在")
    if not client.has_collection(collection_name=manifest["collection"]):
        vectorstore._create_collection(client)
    vectorstore._client = vectorstore._ready_client = client
    cache = EmbeddingCache(Path(manifest["directory"])/"embedding_cache.db",vectorstore.embedding_model,settings.embedding_dimension,workers,tokens_per_minute)
    try:
        with closing(sqlite3.connect(Path(manifest["source_sqlite"]).as_uri()+"?mode=ro",uri=True)) as source_db:
            sources = [row[0] for row in source_db.execute("SELECT filename FROM documents ORDER BY filename")]
        # 默认移除清单外的旧来源，keep_extra 会保留用户上传。
        corpus_ids = {item["doc_id"] for item in manifest["corpus"]["documents"]}
        stale = [] if keep_extra else [source for source in sources if source not in corpus_ids]
        sources = [source for source in sources if source not in stale]
        if stale:
            with closing(sqlite3.connect(Path(manifest["directory"])/"knowledge.db")) as candidate:
                for source in stale:
                    candidate.execute("DELETE FROM documents WHERE filename = ?",(source,))
                    candidate.execute("DELETE FROM parent_chunks WHERE source = ?",(source,))
                candidate.execute("DELETE FROM index_jobs WHERE status IN ('pending','running')")
                candidate.commit()
            manifest["removed"] = stale
            manifest["status"] = "building"
            save(path,manifest)
            print(json.dumps({"removed_from_corpus":stale},ensure_ascii=False),flush=True)
        fields = ["text","vector","source","chunk_id","parent_id"]
        # 页码也一并搬过去：克隆来的块不重新解析，丢了页码就再也补不回来（全零）。
        has_pages = "page_start" in {field["name"] for field in client.describe_collection(collection_name=manifest["source_collection"])["fields"]}
        if has_pages:
            fields += ["page_start","page_end"]
        for source in sources:
            if source in manifest["cloned"]: continue
            escaped = source.replace("\\","\\\\").replace('"','\\"')
            client.delete(collection_name=manifest["collection"],filter=f'source == "{escaped}"')
            iterator = client.query_iterator(collection_name=manifest["source_collection"],filter=f'source == "{escaped}"',output_fields=fields,batch_size=128,consistency_level="Strong")
            try:
                while rows := iterator.next():
                    rows = [{key:row[key] for key in fields} for row in rows]
                    for row in rows:
                        cache.put(row["text"],row["vector"])
                        if not has_pages:
                            row.update(page_start=0,page_end=0)
                    cache.connection.commit()
                    client.insert(collection_name=manifest["collection"],data=rows,timeout=60)
            finally:
                iterator.close()
            manifest["cloned"].append(source)
            manifest["status"] = "building"
            save(path,manifest)
        for item in manifest["corpus"]["documents"]:
            source = item["doc_id"]
            if source in manifest["rebuilt"] or source in manifest["preserved_multimodal"]: continue
            # 非 PDF 默认克隆：它们解析确定、重算一遍只是白花时间。reparse_all 时全部重新解析。
            if not reparse_all and source in sources and not source.lower().endswith(".pdf"): continue
            content = (ROOT / "data/embedded_kb" / source).read_bytes()
            if hashlib.sha256(content).hexdigest() != item["sha256"]: raise ValueError("构建期间原文变化: "+source)
            try:
                chunks = load_and_split_document(content,Path(source).name)
            except ScannedPdfError:
                if source not in sources: raise
                manifest["preserved_multimodal"].append(source)
                save(path,manifest)
                continue
            try:
                vectors = cache.embed([chunk.text for chunk in chunks if chunk.level==3])
                count = vectorstore.insert_chunks(chunks,source,content_hash=item["sha256"],vectors=vectors)
                manifest["rebuilt"].append(source)
                manifest["errors"].pop(source,None)
                manifest["embedding_stats"] = cache.stats
                save(path,manifest)
                print(json.dumps({"rebuilt":source,"chunks":count,"progress":len(manifest["rebuilt"]),"embedding":cache.stats},ensure_ascii=False),flush=True)
            except Exception as exc:
                manifest["errors"][source] = f"{type(exc).__name__}: {exc}"
                manifest["embedding_stats"] = cache.stats
                save(path,manifest)
                raise
        if refresh_multimodal:
            manifest["status"] = "building_multimodal"
            manifest.setdefault("multimodal_refreshed",[])
            save(path,manifest)
            for source in manifest["preserved_multimodal"]:
                if source in manifest["multimodal_refreshed"]: continue
                content = (ROOT / "data/embedded_kb" / source).read_bytes()
                chunks = load_document_chunks(content,Path(source).name,force_multimodal=True)
                vectors = cache.embed([chunk.text for chunk in chunks if chunk.level==3])
                count = vectorstore.insert_chunks(chunks,source,content_hash=hashlib.sha256(content).hexdigest(),vectors=vectors)
                manifest["multimodal_refreshed"].append(source)
                manifest["multimodal_parser_sha256"] = parser_hash
                save(path,manifest)
                print(json.dumps({"multimodal_rebuilt":source,"chunks":count},ensure_ascii=False),flush=True)
        # 旧多模态文本已经带有明确物理页标签，只补元数据，不重复付费识别。
        for source in manifest["preserved_multimodal"]:
            if source in manifest.get("multimodal_refreshed",[]): continue
            escaped = source.replace("\\","\\\\").replace('"','\\"')
            iterator = client.query_iterator(collection_name=manifest["source_collection"],filter=f'source == "{escaped}"',
                                             output_fields=fields,batch_size=128,consistency_level="Strong")
            try:
                client.delete(collection_name=manifest["collection"],filter=f'source == "{escaped}"')
                while rows := iterator.next():
                    data = [{key:row[key] for key in fields} for row in rows]
                    for row in data:
                        match = re.search(r"第(\d+)页[^\n]*图片识别",row["text"][:180])
                        row["page_start"] = row["page_end"] = int(match.group(1)) if match else 0
                    client.insert(collection_name=manifest["collection"],data=data,timeout=30)
            finally:
                iterator.close()
        manifest["status"] = "built"
        save(path,manifest)
    finally:
        cache.connection.close()
        document_store.engine.dispose()
        client.close()


def verify(path: Path, manifest: dict) -> None:
    from pymilvus import MilvusClient
    from embkb.config import settings
    from embkb.documents import document_store
    from embkb.eval.dataset import corpus_manifest
    if manifest["status"] not in {"built","verified"}: raise ValueError("索引尚未完成构建")
    if profile(settings) != manifest["embedding_profile"] or corpus_manifest()["fingerprint"] != manifest["corpus"]["fingerprint"]:
        raise ValueError("构建后的模型或原文已变化")
    client = MilvusClient(settings.milvus_url,timeout=30)
    client.use_database(db_name=manifest["database"])
    with closing(sqlite3.connect(Path(manifest["directory"])/"knowledge.db")) as connection:
        docs = dict(connection.execute("SELECT filename,chunk_count FROM documents"))
        parents = dict(connection.execute("SELECT chunk_id,source FROM parent_chunks"))
    counts = {}
    iterator = client.query_iterator(collection_name=manifest["collection"],filter="id >= 0",output_fields=["source","chunk_id","parent_id"],batch_size=512,consistency_level="Strong")
    seen = set()
    try:
        while rows := iterator.next():
            for row in rows:
                if row["chunk_id"] in seen: raise ValueError("叶块ID重复")
                seen.add(row["chunk_id"])
                if row["parent_id"] and parents.get(row["parent_id"]) != row["source"]: raise ValueError("叶块父引用失效")
                counts[row["source"]] = counts.get(row["source"],0)+1
    finally:
        iterator.close()
        client.close()
        document_store.engine.dispose()
    if counts != docs: raise ValueError("向量与文档计数不一致")
    expected = {item["doc_id"] for item in manifest["corpus"]["documents"]}
    if manifest.get("keep_extra"):
        if not expected <= set(docs): raise ValueError("文档集合不完整")
    elif set(docs) != expected: raise ValueError("文档集合不完整")
    manifest.update(status="verified",verified_count=len(seen),verified_sqlite_signature=state_signature(Path(manifest["directory"])/"knowledge.db"))
    save(path,manifest)
    print({"status":"verified","documents":len(docs),"chunks":len(seen)})


def switch(path: Path, manifest: dict, rollback: bool = False) -> None:
    from embkb.core.index_state import build_lock, load_binding
    root = Path(manifest["root"])
    with build_lock(root):
        current = load_binding(root)
        with closing(sqlite3.connect(current.sqlite_path)) as connection,connection:
            connection.execute("BEGIN IMMEDIATE")
            _switch_locked(path,manifest,rollback)


def _switch_locked(path: Path, manifest: dict, rollback: bool = False) -> None:
    from embkb.core.index_state import atomic_json, load_binding
    root = Path(manifest["root"])
    pointer = root / "active_index.json"
    current = load_binding(root)
    no_active_jobs(current.sqlite_path)
    if rollback:
        data = json.loads(pointer.read_text(encoding="utf-8"))
        previous = data.get("previous")
        if not previous:
            raise ValueError("没有可回滚的上一版索引（上一版已删除）")
        if not (root / previous["sqlite"]).resolve().is_file():
            raise ValueError(f"上一版索引已删除：{previous['sqlite']}，无法回滚")
        if state_signature(current.sqlite_path) != data["activated_signature"]:
            raise ValueError("活动索引已有写入，禁止回滚丢失新增数据")
        if state_signature((root / previous["sqlite"]).resolve(),include_pages=previous.get("signature_mode")!="content") != previous["activated_signature"]:
            raise ValueError("回滚目标已变化")
        atomic_json(pointer,previous)
        print({"active":previous["generation"]})
        return
    if manifest["status"] != "verified": raise ValueError("未验证的索引不能激活")
    if current.generation != manifest["source_generation"] or state_signature(current.sqlite_path,include_pages=False) != manifest["base_signature"]:
        raise ValueError("构建后原索引有变化，禁止覆盖新数据")
    target = Path(manifest["directory"])/"knowledge.db"
    if state_signature(target) != manifest["verified_sqlite_signature"]: raise ValueError("候选SQLite验证后有变化")
    previous = json.loads(pointer.read_text(encoding="utf-8")) if pointer.exists() else {
        "generation":"legacy","sqlite":str(current.sqlite_path.relative_to(root)),"collection":manifest["source_collection"],
        "database":manifest["database"],"embedding_profile":manifest["embedding_profile"],"schema_version":1,
        "activated_signature":manifest["base_signature"],
        "signature_mode":"content",
    }
    atomic_json(pointer,{"generation":manifest["generation"],"sqlite":str(target.relative_to(root)),"collection":manifest["collection"],
                         "database":manifest["database"],"embedding_profile":manifest["embedding_profile"],"schema_version":2,
                         "activated_signature":manifest["verified_sqlite_signature"],"previous":previous})
    print({"active":manifest["generation"],"restart_required":True})


def main():
    for stream in [sys.stdout,sys.stderr]:
        if hasattr(stream,"reconfigure"): stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["plan","build","verify","activate","rollback"])
    parser.add_argument("--name")
    parser.add_argument("--manifest",type=Path)
    parser.add_argument("--workers",type=int,choices=range(1,5),default=3)
    parser.add_argument("--tokens-per-minute",type=int,default=90000,help="批量嵌入的估算token速率上限")
    parser.add_argument("--refresh-multimodal",action="store_true",help="仅在原生重建完成后刷新扫描件/图纸")
    parser.add_argument("--reparse-all",action="store_true",help="非PDF来源也重新解析（解析器变化后必须加）")
    parser.add_argument("--keep-extra",action="store_true",help="保留语料之外的用户上传文档（克隆而不删除）")
    args = parser.parse_args()
    if args.command == "plan":
        if not args.name: parser.error("plan需要--name")
        plan(args.name)
        return
    if not args.manifest: parser.error("需要--manifest")
    path = args.manifest.resolve()
    manifest = json.loads(path.read_text(encoding="utf-8"))
    root = Path(manifest["root"]).resolve()
    directory = Path(manifest["directory"]).resolve()
    name = manifest["generation"]
    if (not re.fullmatch(r"[a-zA-Z0-9_]{1,48}",name)
        or not directory.is_relative_to(root)
        or directory != (root / "index_versions" / name).resolve()
        or path != directory / "manifest.json"
        or manifest["collection"] != f"documents_v_{name}"
        or manifest["collection"] == manifest["source_collection"]):
        raise ValueError("索引清单路径或目标集合不符合隔离规则")
    if args.command in {"build","verify"}:
        os.environ["EMBKB_DATA_DIR"] = manifest["directory"]
        os.environ["MILVUS_COLLECTION"] = manifest["collection"]
        os.environ["MILVUS_DATABASE"] = manifest["database"]
        os.environ["MILVUS_PAGE_METADATA"] = "true"
        os.environ["SESSION_MEMORY_BACKEND"] = "memory"
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
    if args.tokens_per_minute < 1000: parser.error("tokens-per-minute至少1000")
    if args.command == "build":
        from embkb.core.index_state import build_lock
        with build_lock(directory): build(path,manifest,args.workers,args.tokens_per_minute,args.refresh_multimodal,args.reparse_all,args.keep_extra)
    elif args.command == "verify": verify(path,manifest)
    else: switch(path,manifest,args.command=="rollback")


if __name__ == "__main__":
    main()
