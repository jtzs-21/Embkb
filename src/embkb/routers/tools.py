import asyncio

from fastapi import APIRouter, Depends, Header, HTTPException

from embkb.config import settings
from embkb.schemas.tools import KbSearchHit, KbSearchRequest, KbSearchResponse
from embkb.retrieval import vectorstore

router = APIRouter(prefix="/api/tools", tags=["tools"])


async def verify_api_key(x_api_key: str | None = Header(default=None, description="工具接口密钥")):
    """校验工具接口的 API Key（Dify 等外部平台调用时放在 X-API-Key 头）；缺失或错误的 key 一律返回 401（fail closed）。"""
    if settings.tool_api_key is None:
        raise HTTPException(status_code=503, detail="未配置 TOOL_API_KEY")
    if x_api_key is None or x_api_key != settings.tool_api_key:
        raise HTTPException(status_code=401, detail="缺失或无效的 API Key")


@router.post("/kb_search", response_model=KbSearchResponse)
async def kb_search(data: KbSearchRequest, _: None = Depends(verify_api_key)):
    """知识库混合检索工具：返回命中的片段（供 Dify 的 Agent 作为上下文使用）；复用 vectorstore.search_hybrid（BM25 + 向量 + RRF 融合 + 重排），检索是同步阻塞函数，用 to_thread 丢到线程池执行、避免卡住事件循环。"""
    hits = await asyncio.to_thread(vectorstore.search_hybrid, data.query, data.top_k)
    return KbSearchResponse(
        hits=[
            KbSearchHit(
                text=h["text"],
                source=h["source"],
                score=h["score"],
                rerank_score=h.get("rerank_score"),
            )
            for h in hits
        ]
    )
