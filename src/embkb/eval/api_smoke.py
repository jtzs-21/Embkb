"""接口契约冒烟：打真后端验证四个端点的帧序、字段、拒答契约；要真模型，不进 pytest，改管线或帧协议后手动跑。"""

import json
import os
import re
import sys

import httpx

BASE = os.environ.get("APP_URL", "http://127.0.0.1:8000").rstrip("/")

# 四条路各一条覆盖决策树分支；前两条结论稳定（relevance=none / complex），不会因模型抖动随机改判。
CASES = [
    ("简单路", "STM32F103 的 CAN 波特率怎么配置？"),
    ("复杂路", "对比 CAN 和 RS485 在多主场景下的取舍，该选哪个？"),
    ("硬拒答路", "2024 年世界人口大约是多少？"),
    ("寒暄路", "你好"),
]

_failures: list[str] = []


def check(ok: bool, desc: str) -> None:
    print(f"  [{'✓' if ok else '✗'}] {desc}")
    if not ok:
        _failures.append(desc)


def read_sse(question: str) -> list[dict]:
    """把一次流式问答的帧全收下来。"""
    frames: list[dict] = []
    with httpx.stream(
        "POST",
        f"{BASE}/api/rag/ask/stream",
        json={"question": question, "top_k": 5},
        timeout=300.0,
    ) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if line.startswith("data: "):
                frames.append(json.loads(line[6:]))
    return frames


def probe_stream(name: str, question: str) -> None:
    print(f"\n{'=' * 70}\n流式 {name}：{question}\n{'=' * 70}")
    frames = read_sse(question)

    steps = [f["step"] for f in frames if "step" in f]
    tokens = [f for f in frames if "content" in f]
    results = [f["result"] for f in frames if "result" in f]
    errors = [f["error"] for f in frames if "error" in f]

    for s in steps:
        print(
            f"  {s['icon']} {s['label']:<22} | {s['detail']:<28} "
            f"| total {s['elapsed_ms']:>6}ms  +{s['stage_elapsed_ms']:>5}ms"
        )

    check(not errors, f"没有 error 帧（{errors}）")
    if not results:
        check(False, "收到了 result 收尾帧")
        return
    r = results[0]
    trace = r.get("trace") or {}

    print(f"\n  verdict={r.get('verdict')}  引用={len(r.get('citations') or [])} 条")
    print(f"  正文: {(r.get('answer') or '')[:70]}")
    print(
        f"  trace: complexity={trace.get('complexity')} "
        f"relevance={trace.get('evidence_relevance')} "
        f"recall={trace.get('recall_count')}"
    )

    print("\n  —— 帧协议 ——")
    # 上线格式由 `routers/rag.py` 决定：`hits` 在端点翻成 citations/sources，不进帧；前端读的是下面这组。
    for key in ("answer", "sources", "citations", "trace", "verdict"):
        check(key in r, f"收尾帧含 `{key}` 键")
    check("hits" not in r, "收尾帧不含内部键 `hits`（端点已翻成 citations）")
    check(
        r.get("verdict") in ("answer", "no_knowledge"),
        f"verdict 是两个字面量之一（{r.get('verdict')!r}）",
    )
    if steps:
        first_step = frames.index(next(f for f in frames if "step" in f))
        first_token = next((i for i, f in enumerate(frames) if "content" in f), None)
        check(
            first_token is None or first_step < first_token,
            f"步骤帧在答案帧之前（步骤@{first_step}, 首个 content@{first_token}）",
        )
        times = [s["elapsed_ms"] for s in steps]
        check(times == sorted(times), "elapsed_ms 单调递增")
        check(any(s["stage_elapsed_ms"] for s in steps), "stage_elapsed_ms 有非零值")

    print("\n  —— 检索过程可见性 ——")
    labels = [s["label"] for s in steps]
    if any("寒暄" in x for x in labels):
        # 寒暄路故意不检索（`_is_smalltalk`），没有召回/合并/重排是预期，跳过断言。
        print("  （寒暄路不检索，跳过）")
    else:
        recalls = [s for s in steps if "召回" in s["label"]]
        check(bool(recalls), f"报了「召回」（{recalls[0]['label'] if recalls else '没有'}）")
        if recalls:
            check(
                "叶子层 L" in recalls[0]["label"],
                f"召回那步报出了分块层级：{recalls[0]['label']}",
            )
            check(
                any(ch.isdigit() for ch in recalls[0]["detail"]),
                f"召回那步带了条数：{recalls[0]['detail']}",
            )
        check(any("合并" in x for x in labels), "报了「合并」")
        check(any("重排" in x for x in labels), "报了「重排」")

    print("\n  —— 拒答契约（只在拒答时成立）——")
    if r.get("verdict") == "no_knowledge":
        check(bool(tokens), f"拒答推了 content 帧（{len(tokens)} 个）——不推消息会被删掉")
        check(not r.get("citations"), "拒答时引用清空")
        check(
            trace.get("recall_count") is not None,
            f"拒答时检索读数保留（recall={trace.get('recall_count')}）——拒答≠崩溃",
        )
        last = steps[-1]["label"] if steps else ""
        check("未找到" in last, f"时间线以拒答收尾：{last}")
        check("未找到" in (r.get("answer") or ""), "回答文案含「未找到」（评测口径依赖它）")
    else:
        print("  （这题不是拒答，跳过）")


def probe_nonstream(name: str, question: str) -> None:
    """`/ask` 和 `/ask_smart`：要害是 `/ask_smart` 的 route 必须等于实际走的那条路。"""
    print(f"\n{'=' * 70}\n非流式 {name}：{question}\n{'=' * 70}")
    a = httpx.post(f"{BASE}/api/rag/ask", json={"question": question, "top_k": 5}, timeout=300.0)
    a.raise_for_status()
    d = a.json()
    b = httpx.post(
        f"{BASE}/api/rag/ask_smart", json={"question": question, "top_k": 5}, timeout=300.0
    )
    b.raise_for_status()
    s = b.json()

    tr = d.get("trace") or {}
    print(f"  /ask       : verdict={d.get('verdict')} 引用={len(d.get('citations') or [])} trace.complexity={tr.get('complexity')}")
    print(f"  /ask_smart : route={s.get('route')} 引用={len(s.get('citations') or [])}")

    check(d.get("verdict") in ("answer", "no_knowledge"), "/ask 的 verdict 合法")
    check(d.get("trace") is not None, "/ask 返回了 trace")
    actual = tr.get("complexity")
    if actual is not None:
        check(s.get("route") == actual, f"route 与实际管线一致（{actual}）")
    else:
        check(s.get("route") == "simple", "无 complexity 读数时 route 兜底为 simple")
    # 不比回答文本（temperature=0.7 两次本来就不一样），比结构性后果：引用条数。
    check(
        len(s.get("citations") or []) == len(d.get("citations") or []),
        "两个端点结构一致（引用条数相同）",
    )


def probe_agent() -> None:
    """`/api/agent/chat`：Agent 那条路也要有步骤时间线。"""
    print(f"\n{'=' * 70}\nAgent：STM32F103 的 CAN 波特率怎么配置？\n{'=' * 70}")
    frames: list[dict] = []
    with httpx.stream(
        "POST",
        f"{BASE}/api/agent/chat",
        json={"message": "STM32F103 的 CAN 波特率怎么配置？", "session_id": "api-smoke-agent"},
        timeout=300.0,
    ) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if line.startswith("data: "):
                frames.append(json.loads(line[6:]))

    steps = [f["step"] for f in frames if "step" in f]
    tokens = [f for f in frames if "content" in f]
    errors = [f["error"] for f in frames if "error" in f]
    for s in steps:
        print(
            f"  {s['icon']} {s['label']:<18} | {s['detail']:<44} "
            f"| +{s['stage_elapsed_ms']:>5}ms"
        )

    check(not errors, f"没有 error 帧（{errors}）")
    check(bool(tokens), f"有 content 帧（{len(tokens)} 个）")
    check(bool(steps), f"有步骤帧（{len(steps)} 条）")
    labels = [s["label"] for s in steps]
    check(any("思考" in x or "调用" in x for x in labels), "报了「思考」或「调用工具」")
    results = [s for s in steps if "完成" in s["label"] and "回答" not in s["label"]]
    if results:
        check(
            len({s["detail"] for s in results}) == len(results) or len(results) == 1,
            f"每个工具结果都能区分开（{len(results)} 条，{len({s['detail'] for s in results})} 种 detail）",
        )
    # 「回答完成」只能一条：后端推一条，前端 finishSteps 再补一条就是两条。
    check(
        labels.count("回答完成") == 1,
        f"「回答完成」只出现一次（实际 {labels.count('回答完成')} 次）",
    )
    check(any("召回" in x for x in labels), "报了「召回」（含分块层级）")
    check(any("合并" in x for x in labels), "报了「合并」")
    check(any("重排" in x for x in labels), "报了「重排」")
    # 正文里不能混进模型调工具前的英文自言自语（会顺带把时间线顶掉）。
    body = "".join(f["content"] for f in frames if "content" in f)
    check(
        not re.match(r"\s*(I'|I |Let me|Sure|Okay)", body),
        f"正文开头不是模型的英文自言自语（{body[:32]!r}）",
    )


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"目标：{BASE}")
    try:
        httpx.get(f"{BASE}/api/rag/count", timeout=10.0).raise_for_status()
    except Exception as e:
        print(f"\n连不上 {BASE} —— 先起后端：\n"
              f"  .venv/Scripts/python.exe -m uvicorn embkb.api:app --port 8000\n({e})")
        sys.exit(2)

    for name, q in CASES:
        probe_stream(name, q)
    for name, q in CASES[:2]:
        probe_nonstream(name, q)
    probe_agent()

    print(f"\n{'=' * 70}")
    if _failures:
        print(f"✗ {len(_failures)} 条判据没过：")
        for f in _failures:
            print(f"   · {f}")
        sys.exit(1)
    print("✓ 全部判据通过")
    print("=" * 70)


if __name__ == "__main__":
    main()
