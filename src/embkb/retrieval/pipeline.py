"""统一的异步检索入口。"""

import asyncio
import time

from embkb.retrieval import vectorstore
from embkb.retrieval.query_transform import transform_query
from embkb.retrieval.stepback import combine_for_retrieval, generate_stepback_question


async def retrieve(
    question: str, top_k: int = 5, *, use_transform: bool = False,
    use_hyde: bool = False, use_stepback: bool = False,
    rerank_threshold: float | None = None, auto_merge: bool = True,
    trace: dict | None = None, on_stage=None, include_scores: bool = False,
) -> list[dict]:
    """按互斥策略检索，阻塞 I/O 在线程中执行并记录总耗时。"""
    started = time.perf_counter()
    try:
        if use_hyde:
            hits = await vectorstore.search_hybrid_hyde(
                question, top_k, trace=trace, on_stage=on_stage,
                auto_merge=auto_merge, include_scores=include_scores,
            )
        else:
            query, mode = question, "hybrid"
            if use_stepback:
                enhanced = await generate_stepback_question(question)
                query = combine_for_retrieval(question, enhanced)
                mode, label = "hybrid_stepback", "上位问题"
            elif use_transform:
                enhanced = await transform_query(question)
                query = enhanced
                mode, label = "hybrid_transform", "问题改写"
            if mode != "hybrid" and on_stage is not None:
                on_stage("enhance", {"label": label, "query": enhanced})
            hits = await asyncio.to_thread(
                vectorstore.search_hybrid, query, top_k, trace=trace,
                on_stage=on_stage, mode=mode, auto_merge=auto_merge,
                include_scores=include_scores,
            )
        if rerank_threshold is not None and hits:
            scored = [h for h in hits if h.get("rerank_score") is not None]
            if scored:
                hits = [h for h in scored if h["rerank_score"] >= rerank_threshold] or [max(scored, key=lambda h: h["rerank_score"])]
        return hits
    finally:
        if trace is not None:
            trace["retrieval_elapsed_ms"] = round((time.perf_counter() - started) * 1000)
