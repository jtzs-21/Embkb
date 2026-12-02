"""校准门：量硬拒答在真实题库上会误伤多少可答题；误拒率超阈值就不许接线（返回码标放行/拦截）。"""

import asyncio
import json
import sys

from embkb.eval.dataset import EVALUATION_DIR, all_cases, load_dataset, validate_corpus

from embkb.rag.grading import grade_evidence, resolve_route
from embkb.rag.rag import retrieve

# 与 eval/faithfulness.py 一致的检索参数，两个评测的数字才可比
TOP_K = 3

# 并发度：串行要十几分钟，但设太高会把重排服务和 DeepSeek 打到限流、反而更慢。
CONCURRENCY = 4

# **误拒率超过它就不许接线**
FALSE_REJECT_LIMIT = 0.10


async def judge(item: dict, sem: asyncio.Semaphore) -> dict:
    """把一条题走完线上同路径（检索→评分→裁决），返回它的判定轨迹。"""
    q = item.get("retrieval_query") or item["question"]
    async with sem:
        try:
            hits = await retrieve(q, top_k=TOP_K)
            grade = await grade_evidence(q, hits)
            verdict = resolve_route(grade, bool(hits))

            return {
                "id": item["id"],
                "question": q,
                "case_answerable": bool(item["answerable"]),
                "expected": item["expected_behavior"],
                "hits": len(hits),
                "verdict": verdict,
                "relevance": grade.relevance,
                "answerability": grade.answerability,
                "confidence": grade.confidence,
                "reason": grade.reason,
            }
        except Exception as e:  # 判定没跑成 ≠ 判定说不够，必须分开计数
            return {"id": item["id"], "question": q, "error": f"{type(e).__name__}: {e}"}


async def run_group(name: str, items: list[dict], sem: asyncio.Semaphore) -> list[dict]:
    print(f"  跑 {name}（{len(items)} 条）...", flush=True)
    rows = await asyncio.gather(*(judge(it, sem) for it in items))
    errs = [r for r in rows if "error" in r]
    if errs:
        print(f"    ⚠ {len(errs)} 条判定失败（不计入比例）")
        for r in errs[:3]:
            print(f"      {r['id']}: {r['error'][:90]}")
    return rows


def _rate(rows: list[dict], verdict: str) -> tuple[int, int]:
    ok = [r for r in rows if "error" not in r]
    hit = [r for r in ok if r["verdict"] == verdict]
    return len(hit), len(ok)


def report(answered: list[dict], refused: list[dict], clarified: list[dict]) -> bool:
    """打混淆表并给出是否放行的结论。返回 True = 可以接线。"""
    print("\n" + "=" * 68)
    print(f"可答题（{len(answered)} 条，已核对有答案证据）")
    print("=" * 68)

    n_false, n_ok = _rate(answered, "no_knowledge")
    false_rate = n_false / n_ok if n_ok else 0.0

    print(f"  **误拒**          {n_false:3} / {n_ok}  =  {false_rate:.1%}")
    print(f"  误拒上限          {'':5}       {FALSE_REJECT_LIMIT:.1%}")
    if n_false:
        print("\n  被误伤的问题（答得上却被拒）：")
        for r in answered:
            if "error" not in r and r["verdict"] == "no_knowledge":
                print(f"    · [{r['relevance']}/{r['answerability']}] {r['question'][:44]}")
                print(f"      {r['reason'][:100]}")

    print("\n" + "=" * 68)
    print(f"库外题（{len(refused)} 条，expected_behavior=refuse）")
    print("=" * 68)
    n_right, n_neg = _rate(refused, "no_knowledge")
    print(f"  正确拒答          {n_right:3} / {n_neg}  =  {n_right / n_neg:.1%}" if n_neg else "")
    missed = [r for r in refused if "error" not in r and r["verdict"] != "no_knowledge"]
    if missed:
        print(f"\n  漏掉的 {len(missed)} 条（评分器没拦住，会交给生成去判）：")
        for r in missed:
            print(f"    · [{r['relevance']}/{r['answerability']}] {r['question'][:44]}")
        print("  评分器放行不代表生成一定硬答或一定拒答，需由端到端评测验证。")

    print("\n" + "=" * 68)
    print(f"澄清题（{len(clarified)} 条）：拒答不等于正确澄清，需结合场景评测检查正文")
    print("=" * 68)
    askable = [r for r in clarified if r.get("case_answerable")]
    unaskable = [r for r in clarified if not r.get("case_answerable")]
    for label, group in (("可答的歧义题（拒答=误伤）", askable), ("缺条件的纯澄清题（拒答=正常）", unaskable)):
        n_refuse, n_total = _rate(group, "no_knowledge")
        print(f"  {label}：判拒答 {n_refuse} / {n_total}" if n_total else f"  {label}：0 条")
    print("  这组要求指出缺失条件并请求补充；仅凭评分器的答/拒裁决不能判断是否正确澄清。")
    for r in clarified:
        if "error" in r:
            continue
        tag = "拒" if r["verdict"] == "no_knowledge" else "答"
        print(f"    [{tag}] [{r['relevance']}/{r['answerability']}] {r['question'][:40]}")

    errors = [row for row in [*answered, *refused, *clarified] if "error" in row]
    failures = []
    if not n_ok:
        failures.append("没有成功评测的可答题")
    if errors:
        failures.append(f"{len(errors)} 条执行错误，评测不完整")
    if n_ok and false_rate > FALSE_REJECT_LIMIT:
        failures.append(f"误拒率 {false_rate:.1%} > {FALSE_REJECT_LIMIT:.1%}")
    passed = not failures
    print("\n" + "=" * 68)
    if passed:
        print(f"✅ 放行：误拒率 {false_rate:.1%} ≤ {FALSE_REJECT_LIMIT:.1%}，可以接线")
    else:
        print("⛔ 拦截：" + "；".join(failures))
        print("   先排除执行错误，再根据逐题证据分析误拒原因并重跑。")
    print("=" * 68)
    return passed


async def main() -> None:
    dataset = load_dataset()
    validate_corpus(dataset, check_files=True)
    cases = all_cases(dataset)
    answered = [case for case in cases if case["expected_behavior"] == "answer"]
    refused = [case for case in cases if case["expected_behavior"] == "refuse"]
    clarified = [case for case in cases if case["expected_behavior"] == "clarify"]
    print(f"题库 {dataset.dataset_version} / 可答 {len(answered)} / 库外 {len(refused)} / 澄清 {len(clarified)}")
    print(f"阈值先定：可答题误拒率 > {FALSE_REJECT_LIMIT:.0%} 判为不可接线\n")

    sem = asyncio.Semaphore(CONCURRENCY)
    answered_rows = await run_group("可答", answered, sem)
    refused_rows = await run_group("库外", refused, sem)
    clarified_rows = await run_group("澄清", clarified, sem)

    passed = report(answered_rows, refused_rows, clarified_rows)

    out = EVALUATION_DIR / "results/grading_calibration.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {"dataset_version": dataset.dataset_version, "corpus_fingerprint": dataset.corpus_fingerprint, "answered": answered_rows, "refused": refused_rows, "clarified": clarified_rows},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"\n逐条明细 → {out}")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
