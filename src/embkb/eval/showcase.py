"""基于版本化母集进行文档定位与证据定位评测。"""

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

from embkb.eval.dataset import EVALUATION_DIR, SCORABLE_REVIEW_STATUS, all_cases, fingerprint, load_dataset, review_mix, validate_corpus
from embkb.eval.metrics import aggregate, ndcg, score_case
from embkb.eval.provenance import retrieval_signature

K_LIST = [3, 5, 10, 20]
METHODS = ["vector", "bm25", "hybrid", "hybrid_no_merge", "hybrid_transform", "hybrid_hyde", "hybrid_stepback"]


def validate_pool(pool: dict, items: list[dict], methods: list[str], corpus_fingerprint: str, signature: str) -> None:
    """缓存必须来自同一语料和实现，并覆盖本轮全部查询与方法。"""
    if pool.get("corpus_fingerprint") != corpus_fingerprint:
        raise ValueError("候选缓存缺少当前语料版本，不能混用")
    if pool.get("provenance", {}).get("fingerprint") != signature:
        raise ValueError("候选缓存的模型或检索实现版本不一致")
    for item in items:
        key = hashlib.sha256((item.get("retrieval_query") or item["question"]).encode("utf-8")).hexdigest()
        entry = pool.get("queries", {}).get(key, {})
        if any(method not in entry.get("methods", {}) for method in methods):
            raise ValueError(f"候选缓存不完整: {item['id']}")


async def retrieve(method: str, query: str, k: int, *, trace: dict | None = None) -> list[dict]:
    """延迟加载外部服务，默认验证题集不依赖密钥或数据库。"""
    from embkb.retrieval import vectorstore
    from embkb.retrieval.pipeline import retrieve as enhanced
    if method == "vector":
        return await asyncio.to_thread(vectorstore.search, query, k)
    if method == "bm25":
        return await asyncio.to_thread(vectorstore.search_sparse, query, k)
    if method == "hybrid":
        return await asyncio.to_thread(vectorstore.search_hybrid, query, k, trace=trace)
    if method == "hybrid_no_merge":
        return await asyncio.to_thread(vectorstore.search_hybrid, query, k, auto_merge=False, trace=trace)
    flags = {"use_transform": method == "hybrid_transform", "use_hyde": method == "hybrid_hyde", "use_stepback": method == "hybrid_stepback"}
    if not any(flags.values()):
        raise ValueError(method)
    return await enhanced(query, k, trace=trace, **flags)


async def eval_method(method: str, items: list[dict], pool: dict | None = None) -> dict:
    """逐题保留结果和错误，原文证据必须实际出现在检索片段中。"""
    rows = []
    for item in items:
        started = time.perf_counter()
        query = item.get("retrieval_query") or item["question"]
        try:
            if pool is not None:
                key = hashlib.sha256(query.encode("utf-8")).hexdigest()
                cached = pool["queries"][key]["methods"][method]
                hits = cached["hits"]
                retrieval_elapsed_ms = cached.get("elapsed_ms")
            else:
                hits = await retrieve(method, query, max(K_LIST))
                retrieval_elapsed_ms = round((time.perf_counter() - started) * 1000)
            row = {
                "id": item["id"], "question": item["question"], "query": query,
                "domain": item["domain"], "category": item["category"],
                "sources": [hit["source"] for hit in hits],
                "metrics": {str(k): score_case(item, hits, k) for k in K_LIST},
                "retrieval_elapsed_ms": retrieval_elapsed_ms,
                "elapsed_ms": round((time.perf_counter() - started) * 1000),
            }
        except Exception as exc:
            row = {"id":item["id"], "domain":item["domain"], "error":f"{type(exc).__name__}: {exc}"}
        rows.append(row)
    return {"summary":aggregate(rows, K_LIST), "rows":rows}


async def main():
    """默认只跑混合检索，可选择全管线或固定候选缓存。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--methods", nargs="+", default=["hybrid"], choices=[*METHODS, "all"])
    parser.add_argument("--pool-cache", type=Path)
    parser.add_argument("--output", type=Path, default=EVALUATION_DIR / "results/latest_retrieval.json")
    args = parser.parse_args()
    dataset = load_dataset()
    manifest = validate_corpus(dataset, check_files=True)
    cases = all_cases(dataset)
    if any(case["review_status"] not in SCORABLE_REVIEW_STATUS for case in cases):
        raise ValueError("题库包含待复核或已退休题，只能审计，不能生成正式指标")
    items = [case for case in cases if case["must_retrieve_sources"]]
    if not items:
        raise ValueError("题库没有声明必须命中来源的题")
    methods = METHODS if "all" in args.methods else args.methods
    pool = json.loads(args.pool_cache.read_text(encoding="utf-8")) if args.pool_cache else None
    if pool is not None:
        validate_pool(pool, items, methods, manifest["fingerprint"], retrieval_signature()["fingerprint"])
    report = {
        "dataset_version":dataset.dataset_version, "dataset_fingerprint":fingerprint(dataset.model_dump()),
        "corpus_fingerprint":manifest["fingerprint"], "suite":"all_cases",
        "selected_cases":len(cases), "scored_cases":len(items),
        "created_at":datetime.now(timezone.utc).isoformat(),
        "pool_replay":pool is not None,
        "review_mix":review_mix(cases),
        "timing_policy":"elapsed_ms为本轮执行耗时；缓存重放时不代表检索延迟。retrieval_elapsed_ms为原候选收集时延，非独立性能基准。",
        "provenance":pool.get("provenance") if pool else retrieval_signature(),
        "metric_policy":"跑题库全部题目，检索指标只统计带 must_retrieve_sources（doc_id#章节）的题，无核心来源可对齐的题（如超范围拒答）不进分母。三层粒度：doc层=切片来自核心答案文档（最宽泛），section层=切片正文落在标注章节内（doc_id#sec，主指标），evidence层=切片逐字包含标注引文（quote，最严格，引文在 evidence.json）。recall仅覆盖已确认来源，未判断来源不是已判定负例；原文命中是字面证据指标，非语义答案评分。",
        "methods":{},
    }
    for method in methods:
        print(f"{method}: {len(items)} questions", flush=True)
        report["methods"][method] = await eval_method(method, items, pool)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        summary = report["methods"][method]["summary"]
        print(json.dumps({"method":method,"evaluated":summary["evaluated"],"errors":summary["errors"],"at5":summary["5"]},ensure_ascii=False),flush=True)
    print(f"Report: {args.output}")
    if any(result["summary"]["errors"] for result in report["methods"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
