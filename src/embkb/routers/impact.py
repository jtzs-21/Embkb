import asyncio
import json
import logging
import time

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from embkb.config import settings
from embkb.core.paths import DATA_DIR
from embkb.eval.document_impact import MAX_BYTES, candidate_hits, impact_cases, load_version, report_impact
from embkb.eval.grounded_answer import run_grounded_answer
from embkb.eval.rag_regression import judge_answer

router = APIRouter(prefix="/api/rag/impact", tags=["impact"])
logger = logging.getLogger(__name__)


async def _read(file: UploadFile):
    data = await file.read(MAX_BYTES + 1)
    try:
        return await asyncio.to_thread(load_version, file.filename or "", data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/indexes")
def index_versions():
    root = (DATA_DIR / "index_versions").resolve()
    candidates = []
    for path in sorted(root.glob("*/manifest.json")):
        if not path.resolve().is_relative_to(root):
            continue
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(manifest, dict) or not manifest.get("generation"):
            continue
        keys = ("generation", "source_generation", "status", "created_at")
        candidates.append({key: manifest.get(key) for key in keys})
    return {"active": settings.index_generation, "versions": candidates}


@router.post("/compare")
async def compare_documents(
    baseline: UploadFile = File(...), candidate: UploadFile = File(...),
    source: str = Form(min_length=1, max_length=260), baseline_revision: str = Form("", max_length=80),
    baseline_index: str = Form("", max_length=64),
):
    if not source.strip():
        raise HTTPException(422, "请填写引用来源名")
    before, after = await asyncio.gather(_read(baseline), _read(candidate))
    try:
        return await asyncio.to_thread(report_impact, before, after, source.strip(), baseline_revision.strip(), baseline_index.strip())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/rerun")
async def rerun_case(
    candidate: UploadFile = File(...), source: str = Form(min_length=1, max_length=260),
    case_id: str = Form(min_length=1, max_length=96), candidate_sha256: str = Form(pattern=r"^[a-f0-9]{64}$"),
):
    case = await asyncio.to_thread(lambda: impact_cases().get(case_id))
    if not case:
        raise HTTPException(404, "找不到评测题")
    version = await _read(candidate)
    if version.digest != candidate_sha256:
        raise HTTPException(409, "候选文件与对照时不同，请重新比较")
    started = time.perf_counter()
    hits = await asyncio.to_thread(candidate_hits, case, version, source.strip())
    try:
        async with asyncio.timeout(settings.rag_timeout_seconds):
            answer = await run_grounded_answer(case, hits, started)
            judgment = None
            try:
                judgment = await judge_answer(case, answer)
            except Exception:
                logger.warning("Impact evaluation judge unavailable for %s", case_id, exc_info=True)
    except Exception as exc:
        logger.warning("Candidate review unavailable for %s", case_id, exc_info=True)
        raise HTTPException(502, "候选资料问答服务暂不可用") from exc
    return {**answer, "case_id": case_id, "question": case["question"], "candidate_sha256": version.digest,
            "mode": "candidate_document", "judgment": judgment}
