"""文档元数据存储（SQLite + SQLAlchemy）：记录上传文档的文件名/内容哈希/片段数/上传时间，支撑去重、文档列表、按文档删除；返回普通 dict 而非 ORM 对象，避免 session 关闭后访问报错。"""

from datetime import datetime, timedelta
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, delete, inspect, or_, select, text, update
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from embkb.core.paths import DATA_DIR, PROJECT_ROOT
from embkb.core.index_state import active_binding, load_binding, StaleIndexError

DATA_DIR.mkdir(parents=True, exist_ok=True)

# check_same_thread=False：FastAPI 是多线程的，SQLite 默认只允许一个线程用连接，关掉这个检查才能多线程访问
_DATABASE_PATH = active_binding().sqlite_path.resolve()
engine = create_engine(
    f"sqlite:///{_DATABASE_PATH}",
    connect_args={"check_same_thread": False},
)

SessionLocal = sessionmaker(bind=engine, autoflush=False)


@contextmanager
def write_session():
    with SessionLocal() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        if load_binding(DATA_DIR).sqlite_path.resolve() != _DATABASE_PATH:
            raise StaleIndexError("索引版本已切换，请重启API和索引worker后继续写入。")
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。SQLAlchemy 靠它把 class 和表关联起来。"""

    pass


class Document(Base):
    """已上传文档的元数据——对应 documents 表（filename / content_hash / chunk_count / created_at）。"""

    __tablename__ = "documents"  # 表名（默认会用类名，显式指定更清晰）

    id: Mapped[int] = mapped_column(primary_key=True)  # 主键：每条记录的唯一编号，自动递增
    filename: Mapped[str]
    content_hash: Mapped[str] = mapped_column(unique=True)  # 内容哈希，unique=不能重复（去重的依据）
    chunk_count: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=datetime.now)  # 上传时间，默认当前时间


class ParentChunk(Base):
    """非叶块的原文（L1/L2，L3 叶块在 Milvus）——auto-merging 的「合并终点」，记着 parent_id 可走两跳合并；父块不参与检索只按 id 取回，故放关系库不占 Milvus 内存/索引。"""

    __tablename__ = "parent_chunks"

    chunk_id: Mapped[str] = mapped_column(primary_key=True)
    # 上一级的 id；L1 没有上级，留空字符串（不是 NULL）
    parent_id: Mapped[str] = mapped_column(default="")
    # 所属 L1 的 id：合并时做归属校验，避免把不同章节的块并到一起
    root_id: Mapped[str] = mapped_column(default="")
    source: Mapped[str] = mapped_column(index=True)  # 便于按文档删除
    level: Mapped[int]  # 1 或 2
    text: Mapped[str]
    page_start: Mapped[int] = mapped_column(default=0)
    page_end: Mapped[int] = mapped_column(default=0)


class IndexJob(Base):
    """一次「上传 → 入库」的后台任务：解析+向量化耗时长，先落盘建任务立刻返回，由 worker 慢慢做；stored_path 存磁盘路径因 worker 读不到上传请求的内存字节。注意本类必须定义在 create_all 之前，否则表建不出来。"""

    __tablename__ = "index_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str]
    stored_path: Mapped[str]
    doc_type: Mapped[str] = mapped_column(default="auto")
    content_hash: Mapped[str] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(default="pending", index=True)
    chunk_count: Mapped[int] = mapped_column(default=0)
    error: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(default=datetime.now)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)
    owner: Mapped[str] = mapped_column(default="")
    lease_until: Mapped[datetime | None] = mapped_column(default=None)


def _drop_legacy_parent_chunks() -> None:
    """丢掉旧版 parent_chunks 表（旧结构无 chunk_id/level，create_all 幂等不改结构会让新代码查询报错）；父块是可重算的派生数据，只在结构确实对不上时才丢，不误伤新表。"""
    from sqlalchemy import inspect

    inspector = inspect(engine)
    if "parent_chunks" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("parent_chunks")}
    if "chunk_id" in columns and "level" in columns:
        return  # 已经是新结构
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE parent_chunks"))


_drop_legacy_parent_chunks()

Base.metadata.create_all(engine)


def _add_page_columns() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = {column["name"] for column in inspect(connection).get_columns("parent_chunks")}
        for name in ["page_start","page_end"]:
            if name not in columns:
                connection.execute(text(f"ALTER TABLE parent_chunks ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0"))


_add_page_columns()


def _add_job_lease_columns() -> None:
    """为既有任务表增补可空租约，不更改任务和文档内容。"""
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = {column["name"] for column in inspect(connection).get_columns("index_jobs")}
        if "owner" not in columns:
            connection.execute(text("ALTER TABLE index_jobs ADD COLUMN owner VARCHAR NOT NULL DEFAULT ''"))
        if "lease_until" not in columns:
            connection.execute(text("ALTER TABLE index_jobs ADD COLUMN lease_until DATETIME"))


_add_job_lease_columns()


def _backfill_corpus_sources() -> None:
    """把语料文档的 filename 修成入库时真正用的 source（每次启动都跑，必须幂等）：批量入库写 Milvus/父块用相对路径、documents 表却记了裸文件名，删除端点拿 filename 删 source 对不上；只回填 basename 在父块表/语料目录唯一命中的行，重名多来源跳过不猜。"""
    with write_session() as session:
        sources = {s for (s,) in session.execute(select(ParentChunk.source).distinct())}
        if not sources:
            return  # 空库（刚克隆）没什么可回填的
        docs = list(session.execute(select(Document)).scalars())
        # 同一 filename 有两行时不改：一对多反推不出谁是谁
        counts: dict[str, int] = {}
        for d in docs:
            counts[d.filename] = counts.get(d.filename, 0) + 1
        changed = 0
        for doc in docs:
            if doc.filename in sources or counts[doc.filename] > 1:
                continue  # 本来就相等（上传路径 / 已回填过）／重名反推不出
            base = Path(doc.filename).name
            cands = [s for s in sources if s.endswith("/" + base)]
            if len(cands) == 1:
                doc.filename = cands[0]
                changed += 1
        corpus_dir = PROJECT_ROOT / "data" / "embedded_kb"
        if corpus_dir.is_dir():
            on_disk: dict[str, list[str]] = {}
            for f in corpus_dir.rglob("*"):
                if f.is_file():
                    rel = str(f.relative_to(corpus_dir)).replace("\\", "/")
                    on_disk.setdefault(f.name, []).append(rel)
            for doc in docs:
                if doc.filename in sources or counts[doc.filename] > 1:
                    continue
                rels = on_disk.get(Path(doc.filename).name, [])
                # 比一下再改：这些行的 source 不在父块表里，第一道 continue 挡不住，不比值的话每次启动都会把改过的再数一遍
                if len(rels) == 1 and doc.filename != rels[0]:
                    doc.filename = rels[0]
                    changed += 1
        if changed:
            session.commit()
            print(f"已回填 {changed} 条文档记录的 source（filename 与删除键对齐）")


_backfill_corpus_sources()


def _to_dict(doc: Document) -> dict:
    """把 ORM 对象转成普通 dict，避免 session 关闭后再访问属性报 DetachedInstanceError。"""
    return {
        "id": doc.id,
        "filename": doc.filename,
        "content_hash": doc.content_hash,
        "chunk_count": doc.chunk_count,
        "created_at": doc.created_at,
    }


def add_document(filename: str, content_hash: str, chunk_count: int) -> dict:
    """新增一条文档记录，返回含数据库生成 id 的 dict。"""
    with write_session() as session:
        doc = Document(
            filename=filename,
            content_hash=content_hash,
            chunk_count=chunk_count,
        )
        session.add(doc)
        session.commit()
        session.refresh(doc)  # 把 id（数据库自动生成）刷回来
        return _to_dict(doc)


def find_by_hash(content_hash: str) -> dict | None:
    """按内容哈希找文档（上传去重：同内容不重复入库），没有返回 None。"""
    with SessionLocal() as session:
        doc = session.execute(
            select(Document).where(Document.content_hash == content_hash)
        ).scalar_one_or_none()
        return _to_dict(doc) if doc else None


def find_by_basename(filename: str) -> dict | None:
    """按 basename（Path(x).name）找已存在的文档（同名冲突检查），路径前缀不算数：chunk id 的 doc_key 从文件名算，同名不同路径会算出同一套 chunk id 撞主键或误删；表小就全取出来在 Python 里比，避免 SQL LIKE 把 _ % 当通配符造成假命中。"""
    base = Path(filename).name
    with SessionLocal() as session:
        for doc in session.execute(select(Document)).scalars():
            if Path(doc.filename).name == base:
                return _to_dict(doc)
    return None


def find_by_id(doc_id: int) -> dict | None:
    """按主键 id 找文档，没有返回 None。"""
    with SessionLocal() as session:
        doc = session.get(Document, doc_id)
        return _to_dict(doc) if doc else None


def list_documents() -> list[dict]:
    """列出所有文档，按上传时间倒序（最新的在前面）。"""
    with SessionLocal() as session:
        docs = session.execute(
            select(Document).order_by(Document.created_at.desc())
        ).scalars().all()
        return [_to_dict(d) for d in docs]


def delete_document(doc_id: int) -> dict | None:
    """删除文档元数据并返回被删的文档（调用方要用它的 filename 删 Milvus），不存在返回 None；这里只删 SQLite 记录。"""
    with write_session() as session:
        doc = session.get(Document, doc_id)
        if doc is None:
            return None
        deleted = _to_dict(doc)  # 先转 dict 保存好，因为 delete 后对象就"失效"了
        session.delete(doc)
        session.commit()
        return deleted


def clear_all() -> int:
    """清空所有文档元数据和父块，返回清空条数。必须和 vectorstore.clear_collection() 一起调，否则 Milvus 清了但 SQLite 还留旧记录（旧哈希会让文档无法重新上传）；父块一并清，只清一半同样留脏数据。"""
    with write_session() as session:
        result = session.execute(delete(Document))
        session.execute(delete(ParentChunk))
        session.commit()
        return result.rowcount


def clear_index(clear_vectors) -> int:
    """阻止在途任务与清空交错，在同一事务中移除 SQLite 索引信息。"""
    with write_session() as session:
        active = session.scalar(select(IndexJob.id).where(IndexJob.status.in_([JOB_PENDING, JOB_RUNNING])).limit(1))
        if active is not None:
            raise ValueError("仍有文档正在入库，请等待任务结束后再清空")
        removed = clear_vectors()
        session.execute(delete(Document))
        session.execute(delete(ParentChunk))
        session.commit()
        return removed


def delete_index(doc_id: int, delete_vectors) -> tuple[dict, int] | None:
    """在任务认领之外串行删除某个文档的向量、父块和元数据。"""
    with write_session() as session:
        document = session.get(Document, doc_id)
        if document is None:
            return None
        active = session.scalar(select(IndexJob.id).where(
            IndexJob.filename == document.filename, IndexJob.status.in_([JOB_PENDING, JOB_RUNNING]),
        ).limit(1))
        if active is not None:
            raise ValueError("该文档正在入库，请等待任务结束后再删除")
        result = _to_dict(document)
        removed = delete_vectors(document.filename)
        session.execute(delete(ParentChunk).where(ParentChunk.source == document.filename))
        session.delete(document)
        session.commit()
        return result, removed


def add_parents(rows: list[dict]) -> int:
    """批量写入非叶块（L1/L2），返回写入条数；重新入库前会按 source 删旧块，故不用处理冲突。"""
    if not rows:
        return 0
    with write_session() as session:
        session.add_all(ParentChunk(**row) for row in rows)
        session.commit()
        return len(rows)


def publish_index(source: str, parents: list[dict], chunk_count: int, content_hash: str | None) -> None:
    """在同一 SQLite 事务中替换父块并发布文档元数据。"""
    with write_session() as session:
        session.execute(delete(ParentChunk).where(ParentChunk.source == source))
        session.add_all(ParentChunk(**row) for row in parents)
        if content_hash is not None:
            existing = session.scalar(select(Document).where(Document.filename == source))
            if existing is None:
                session.add(Document(filename=source,content_hash=content_hash,chunk_count=chunk_count))
            else:
                existing.content_hash = content_hash
                existing.chunk_count = chunk_count


def get_parents(chunk_ids: list[str]) -> dict[str, dict]:
    """按 id 批量取回非叶块，返回 {chunk_id: {text, parent_id, level, root_id}}；带上 parent_id 支持第二跳合并（L3 并到 L2 后再顺 parent_id 找 L1），in_() 一次查完避免逐个查库。"""
    if not chunk_ids:
        return {}
    with SessionLocal() as session:
        rows = session.execute(
            select(ParentChunk).where(ParentChunk.chunk_id.in_(chunk_ids))
        ).scalars().all()
        return {
            r.chunk_id: {
                "text": r.text,
                "parent_id": r.parent_id,
                "root_id": r.root_id,
                "level": r.level,
                "page_start": r.page_start,
                "page_end": r.page_end,
            }
            for r in rows
        }


def delete_parents_by_source(source: str) -> int:
    """删除某文档的全部父块（配合 vectorstore.delete_by_source 使用）。"""
    with write_session() as session:
        result = session.execute(
            delete(ParentChunk).where(ParentChunk.source == source)
        )
        session.commit()
        return result.rowcount



JOB_PENDING = "pending"
JOB_RUNNING = "running"
JOB_DONE = "done"
JOB_FAILED = "failed"


def _job_to_dict(job: IndexJob) -> dict:
    """把任务行转成 dict，返回全部列——worker 要用 stored_path/content_hash，只挑字段迟早漏（曾因此 KeyError）；API 那边由 IndexJobInfo 过滤，多余字段不会暴露。"""
    return {
        c.name: getattr(job, c.name) for c in IndexJob.__table__.columns
    }


def create_job(filename: str, stored_path: str, doc_type: str, content_hash: str) -> dict:
    """串行认领上传内容，复用活动任务并原子检查文件名冲突。"""
    with write_session() as session:
        existing = session.scalar(select(Document).where(Document.content_hash == content_hash))
        if existing:
            return {"id": None, "status": JOB_DONE, "chunk_count": existing.chunk_count, "stored_path": ""}
        active = session.scalars(select(IndexJob).where(IndexJob.status.in_([JOB_PENDING, JOB_RUNNING]))).all()
        for job in active:
            if job.content_hash == content_hash:
                return _job_to_dict(job)
        base = Path(filename).name
        names = [j.filename for j in active]
        names.extend(session.scalars(select(Document.filename)))
        if any(Path(name).name == base for name in names):
            raise ValueError(f"已存在同名文档或待处理任务「{base}」，请改名后再上传")
        job = IndexJob(filename=filename, stored_path=stored_path, doc_type=doc_type, content_hash=content_hash)
        session.add(job)
        session.commit()
        session.refresh(job)
        return _job_to_dict(job)


LEASE_SECONDS = 120


def claim_next_job() -> dict | None:
    """原子认领任务并分配独立租约。"""
    import uuid

    with write_session() as session:
        job = session.scalar(select(IndexJob).where(IndexJob.status == JOB_PENDING).order_by(IndexJob.id).limit(1))
        if job is None:
            return None
        job.status = JOB_RUNNING
        job.started_at = datetime.now()
        job.owner = uuid.uuid4().hex
        job.lease_until = datetime.now() + timedelta(seconds=LEASE_SECONDS)
        session.commit()
        session.refresh(job)
        return _job_to_dict(job)


def renew_job(job_id: int, owner: str) -> bool:
    """仅为仍由当前 worker 持有的任务续租。"""
    with write_session() as session:
        result = session.execute(update(IndexJob).where(
            IndexJob.id == job_id, IndexJob.owner == owner, IndexJob.status == JOB_RUNNING,
        ).values(lease_until=datetime.now() + timedelta(seconds=LEASE_SECONDS)))
        return bool(result.rowcount)


def finish_job(job_id: int, chunk_count: int, owner: str | None = None) -> bool:
    """完成当前持有的任务并释放租约。"""
    with write_session() as session:
        statement = update(IndexJob).where(IndexJob.id == job_id, IndexJob.status == JOB_RUNNING)
        if owner is not None:
            statement = statement.where(IndexJob.owner == owner)
        result = session.execute(statement.values(
            status=JOB_DONE, chunk_count=chunk_count, error="", finished_at=datetime.now(), lease_until=None,
        ))
        return bool(result.rowcount)


def fail_job(job_id: int, error: str, owner: str | None = None) -> None:
    """记录当前持有任务的失败原因。"""
    with write_session() as session:
        statement = update(IndexJob).where(IndexJob.id == job_id, IndexJob.status == JOB_RUNNING)
        if owner is not None:
            statement = statement.where(IndexJob.owner == owner)
        session.execute(statement.values(status=JOB_FAILED, error=str(error)[:500], finished_at=datetime.now(), lease_until=None))


def get_job(job_id: int) -> dict | None:
    """查询任务状态。"""
    with SessionLocal() as session:
        job = session.get(IndexJob, job_id)
        return _job_to_dict(job) if job else None


def list_jobs(limit: int = 20, ids: list[int] | None = None) -> list[dict]:
    """查询指定批次，或返回最近任务及仍活跃的任务。"""
    with SessionLocal() as session:
        statement = select(IndexJob)
        if ids is not None:
            statement = statement.where(IndexJob.id.in_(ids))
        else:
            recent = select(IndexJob.id).order_by(IndexJob.id.desc()).limit(limit)
            statement = statement.where(or_(IndexJob.id.in_(recent), IndexJob.status.in_([JOB_PENDING, JOB_RUNNING])))
        return [_job_to_dict(j) for j in session.scalars(statement.order_by(IndexJob.id.desc()))]


def requeue_stale_jobs() -> int:
    """只回收已过期租约，旧版任务按开始时间给足宽限期。"""
    now = datetime.now()
    cutoff = now - timedelta(seconds=LEASE_SECONDS)
    with write_session() as session:
        result = session.execute(update(IndexJob).where(
            IndexJob.status == JOB_RUNNING,
            or_(IndexJob.lease_until < now, (IndexJob.lease_until.is_(None)) & (IndexJob.started_at < cutoff)),
        ).values(status=JOB_PENDING, started_at=None, owner="", lease_until=None))
        return result.rowcount
