import asyncio
import hashlib
import uuid
from fractions import Fraction
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from embkb.core.can_timing import calculate_timing
from embkb.core.stm32_registers import get_register
from embkb.schemas.can_timing import CanTimingRequest, CanTimingResponse
from embkb.schemas.rag import (
    AskRequest,
    AskResponse,
    CountResponse,
    DebugHit,
    DebugResponse,
    DocumentInfo,
    DocumentListResponse,
    IndexJobInfo,
    IndexJobListResponse,
    SmartAskResponse,
    UploadResponse,
    citations_from_hits as _to_citations,
)
from embkb.core.paths import UPLOAD_STAGING_DIR
from embkb.documents import document_store
from embkb.retrieval import vectorstore
from embkb.rag.can_diagnostics import DiagnoseRequest, diagnose
from embkb.rag.rag import retrieve, run_pipeline_events
from embkb.rag.stm32_can import BTR, PCLK1, PROTOCOL, TIMING
from embkb.rag.stm32_chip import chip_catalog, register_details
from embkb.routers.streaming import event_response
from embkb.workers.supervisor import ensure_index_worker

router = APIRouter(prefix="/api/rag", tags=["rag"])


@router.get("/can/chip")
def can_chip():
    """列出 STM32F103C8T6 资料包的来源和已收录的 bxCAN 寄存器。"""
    return chip_catalog()


@router.post("/can/diagnose")
def diagnose_can(data: DiagnoseRequest):
    return diagnose(data)


@router.get("/can/register")
def can_register(
    name: str = Query(min_length=1, max_length=32),
    field: str | None = Query(None, max_length=32),
    value: int | None = Query(None, ge=0, le=0xFFFFFFFF),
):
    register = get_register(name)
    if register is None or (field is not None and register.field(field) is None):
        raise HTTPException(status_code=404, detail="资料包未收录该寄存器或位域")
    return register_details(register, field.upper() if field else None, value)


@router.post("/can/timing", response_model=CanTimingResponse)
def can_timing(data: CanTimingRequest):
    """计算 STM32F103C8T6 的候选位时序。"""
    count, candidates, closest = calculate_timing(
        data.pclk1_hz, data.bitrate_hz, Fraction(data.sample_point_pct), data.sjw,
        data.max_bitrate_error_ppm, data.limit,
    )
    return CanTimingResponse(
        match_count=count, candidates=candidates, closest=closest,
        citations=_to_citations([passage.hit() for passage in (PCLK1, PROTOCOL, TIMING, BTR)]),
    )

ALLOWED_EXTENSIONS = {
    ".pdf", ".txt", ".md", ".log", ".csv",
    ".html", ".htm", ".docx", ".xlsx", ".pptx",
}


MAX_UPLOAD_BYTES = 100 * 1024 * 1024


def _stage_upload(file) -> tuple[Path, str]:
    """分块落盘并增量计算哈希，失败时移除本次临时文件。"""
    UPLOAD_STAGING_DIR.mkdir(parents=True, exist_ok=True)
    staged = UPLOAD_STAGING_DIR / (uuid.uuid4().hex + ".upload")
    digest = hashlib.sha256()
    size = 0
    try:
        with staged.open("xb") as destination:
            while block := file.read(512 * 1024):
                size += len(block)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="文件超过 100 MiB 上限")
                digest.update(block)
                destination.write(block)
        if not size:
            raise HTTPException(status_code=400, detail="文件是空的")
        return staged, digest.hexdigest()
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


@router.post("/upload", response_model=UploadResponse)
async def upload_pdf(file: UploadFile = File(...), doc_type: str = Form("auto")):
    """分块接收文档，原子复用相同内容的待处理任务。"""
    filename = Path(file.filename or "").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"不支持的文件类型 {ext}，仅支持: {', '.join(sorted(ALLOWED_EXTENSIONS))}")
    if doc_type not in {"auto", "image"}:
        raise HTTPException(status_code=422, detail="doc_type 仅支持 auto 或 image")
    staged, content_hash = await asyncio.to_thread(_stage_upload, file.file)
    try:
        job = await asyncio.to_thread(document_store.create_job, filename, str(staged), doc_type, content_hash)
    except ValueError as exc:
        await asyncio.to_thread(staged.unlink, missing_ok=True)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BaseException:
        await asyncio.to_thread(staged.unlink, missing_ok=True)
        raise
    if job["stored_path"] != str(staged):
        await asyncio.to_thread(staged.unlink, missing_ok=True)
    # worker 的租约避免并发认领同一任务。
    if job["id"] is not None:
        await asyncio.to_thread(ensure_index_worker)
    return UploadResponse(
        filename=filename, job_id=job["id"], status=job["status"],
        duplicated=job["id"] is None, chunk_count=job.get("chunk_count", 0),
    )


@router.get("/upload/jobs", response_model=IndexJobListResponse)
def list_upload_jobs(ids: list[int] | None = Query(None, max_length=200)):
    """列出最近的索引任务——页面刷新后据此恢复上传进度。"""
    jobs = document_store.list_jobs(ids=ids)
    return IndexJobListResponse(
        jobs=[IndexJobInfo(**j) for j in jobs],
        total=len(jobs),
    )


@router.get("/upload/jobs/{job_id}")
def get_upload_job(job_id: int):
    """查一个索引任务的状态：pending / running / done / failed；failed 时 error 字段里有原因。"""
    job = document_store.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return IndexJobInfo(**job)


@router.get("/documents", response_model=DocumentListResponse)
def list_documents():
    """列出已上传的所有文档（文件名、片段数、上传时间）。"""
    docs = document_store.list_documents()
    return DocumentListResponse(
        documents=[DocumentInfo(**d) for d in docs],
        total=len(docs),
    )


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: int):
    """按文档删除：移除该文档的向量数据 + 元数据记录（① 删 Milvus 里的向量 chunk ② 删 SQLite 里的父块 ③ 删文档元数据记录）。"""
    try:
        result = document_store.delete_index(doc_id, vectorstore.delete_by_source)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    doc, removed = result
    return {
        "message": "已删除",
        "filename": doc["filename"],
        "removed_chunks": removed,
    }




async def _drain(data: AskRequest) -> dict:
    """把事件流排干，只留收尾那一帧（非流式的两个端点用它）：和流式端点跑的是同一套编排（`run_pipeline_events`），"什么时候会拒答"两边永远一致；排干而不中断（中途 break 会把生成器连同它持有的 async 任务一起丢掉，可能留下没被 await 的 task）。"""
    result: dict = {"answer": "", "hits": [], "trace": {}, "verdict": "answer"}
    async for event in run_pipeline_events(
        data.question,
        data.top_k,
        use_transform=data.use_transform,
        use_hyde=data.use_hyde,
        use_stepback=data.use_stepback,
        session_id=data.session_id,
        allow_web=data.allow_web,
        scope=data.scope,
    ):
        if "result" in event:
            result = event["result"]
    return result


@router.post("/ask", response_model=AskResponse)
async def ask(data: AskRequest):
    """基于已上传文档回答问题（非流式）；可开关的检索优化（默认纯混合）：use_transform → Query 转换（往具体走，提炼术语）、use_hyde → HyDE 假设文档嵌入、use_stepback → Step-back（往抽象走，生成上位问题）。"""
    r = await _drain(data)
    return AskResponse(
        answer=r["answer"],
        sources=[h["source"] for h in r["hits"]],  # 兼容：只返回文件名列表
        citations=_to_citations(r["hits"]),
        verdict=r["verdict"],
        trace=r["trace"],
    )


@router.post("/ask/stream")
async def ask_stream(data: AskRequest):
    """基于已上传文档回答问题——**流式**版：检索走到哪一站就报哪一站、答案逐 token 出来（帧格式四种：step/content/result/error），步骤帧的图标/文案/耗时全由后端给（`rag/steps.py`，只有管线知道那些数字的语义）。"""

    return event_response(
        run_pipeline_events(
            data.question, data.top_k, use_transform=data.use_transform,
            use_hyde=data.use_hyde, use_stepback=data.use_stepback, session_id=data.session_id,
            allow_web=data.allow_web, scope=data.scope,
        ),
        "RAG 请求失败", map_answer=True,
    )


@router.post("/ask_smart", response_model=SmartAskResponse)
async def ask_smart(data: AskRequest):
    """智能路由问答：简单问题走传统 RAG，复杂问题走 Agentic RAG，route 字段告诉调用方走了哪条路（"simple" / "complex"）；这是 `/ask/stream` 的别名，跑同一个 `run_pipeline_events`，只是把编排层已经算好的 complexity 读出来填进 route（不重复分类）。"""
    r = await _drain(data)
    return SmartAskResponse(
        answer=r["answer"],
        # 寒暄走快捷路径，对外报告为 simple。
        route=r["trace"].get("complexity") or "simple",
        citations=_to_citations(r["hits"]),
        verdict=r["verdict"],
        trace=r["trace"],
    )


@router.get("/debug", response_model=DebugResponse)
async def debug(
    question: str,
    rerank: bool = Query(..., description="是否使用重排"),
    top_k: int = 5,
    use_transform: bool = Query(False, description="问题改写（往具体走）"),
    use_hyde: bool = Query(False, description="HyDE 假设文档嵌入"),
    use_stepback: bool = Query(False, description="Step-back（抽象上位问题）"),
):
    """调试端点：返回检索到的片段，含向量分数和重排分数（rerank_score 对比「重排前 vs 重排后」的排序差异）；三个增强参数和 `/ask` 那套是**同一套语义**（互斥，判定顺序 hyde → stepback → transform），但这条路**只检索、不生成**；rerank=False 时三个增强无意义（走纯向量、没有重排分可比），忽略它们。"""
    trace: dict = {}
    if rerank:
        hits = await retrieve(
            question,
            top_k,
            use_transform=use_transform,
            use_hyde=use_hyde,
            use_stepback=use_stepback,
            trace=trace,
            include_scores=True,
        )
        return DebugResponse(
            question=question,
            hits=[
                DebugHit(
                    text=h["text"],
                    source=h["source"],
                    score=h["score"],
                    rerank_score=h.get("rerank_score"),
                    merged=bool(h.get("merged")),
                    merged_child_count=h.get("merged_child_count", 0),
                    text_length=len(h["text"]),
                )
                for h in hits
            ],
            trace=trace,
        )
    else:
        hits = await asyncio.to_thread(vectorstore.search, question, top_k)
        return DebugResponse(
            question=question,
            hits=[
                DebugHit(
                    text=h["text"],
                    source=h["source"],
                    score=h["score"],
                    rerank_score=None,
                    text_length=len(h["text"]),
                )
                for h in hits
            ],
            trace={"retrieval_mode": "dense_only", "rerank_applied": False},
        )

@router.get("/count")
def get_count():
    """返回当前向量库中已存储的文本块数量。"""
    count = vectorstore.count_chunks()
    return CountResponse(chunk_count=count)


@router.delete("/clear")
def clear():
    """清空整个向量库 + 文档元数据（保持一致，避免脏数据）。"""
    try:
        removed = document_store.clear_index(vectorstore.clear_collection)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"message": "已清空", "removed": removed}
