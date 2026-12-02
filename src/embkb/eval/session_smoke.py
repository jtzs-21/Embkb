"""会话记忆契约冒烟：不给 session_id 行为不变（评测基线不动），给了就真落历史（含拒答）。"""

import json
import os
import sys

import httpx

BASE = os.environ.get("APP_URL", "http://127.0.0.1:8000").rstrip("/")

Q1 = "STM32F103 用的是什么内核？"
Q2 = "它最高能跑到多少主频？"
Q_REJECT = "2024 年世界人口大约是多少？"

_failures: list[str] = []


def check(ok: bool, desc: str, extra: str = "") -> None:
    print(f"  [{'✓' if ok else '✗'}] {desc}" + (f"  {extra}" if extra else ""))
    if not ok:
        _failures.append(desc)


def sessions() -> dict[str, dict]:
    r = httpx.get(f"{BASE}/api/chat/sessions", timeout=30)
    r.raise_for_status()
    return {s["session_id"]: s for s in r.json()["sessions"]}


def ask(question: str, session_id: str | None = None, *, on_step=None) -> dict:
    """打一次流式问答，把帧排干，返回收尾载荷 + 拼出来的正文。"""
    body: dict = {"question": question, "top_k": 3}
    if session_id is not None:
        body["session_id"] = session_id

    result: dict = {}
    answer = ""
    with httpx.stream("POST", f"{BASE}/api/rag/ask/stream", json=body, timeout=180) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line.startswith("data: "):
                continue
            frame = json.loads(line[6:])
            if "step" in frame and on_step:
                on_step(frame["step"])
            if "content" in frame:
                answer += frame["content"]
            if "result" in frame:
                result = frame["result"]
    result["_streamed"] = answer
    return result


def detail(session_id: str) -> dict | None:
    r = httpx.get(f"{BASE}/api/chat/sessions/{session_id}", timeout=30)
    return r.json() if r.status_code == 200 else None


def main() -> int:
    print(f"后端: {BASE}")
    before = sessions()
    print(f"开始前已有 {len(before)} 条会话\n")

    # ---- ① 不给 session_id：一条都不该多出来 ----
    print("===== ① 不带 session_id（评测走的这条）=====")
    r = ask(Q1)
    after_plain = sessions()
    new_plain = set(after_plain) - set(before)
    print(f"  答案 {len(r.get('answer') or '')} 字 · verdict={r.get('verdict')}")
    check(
        not new_plain,
        "一个会话都没多出来（没有 session_id 就不记历史）",
        f"多出来的是 {new_plain}" if new_plain else "",
    )
    # 提示词不能被动过：「对话历史」那段只该在有历史时才出现。
    check(
        "对话历史" not in json.dumps(r.get("trace") or {}, ensure_ascii=False),
        "收尾帧里没有历史的痕迹",
    )

    # ---- ② 给了 session_id：这一轮要落进历史 ----
    print("\n===== ② 带 session_id（前端走的这条）=====")
    sid = "kb-sessionsmoke-aaaaaa"
    httpx.delete(f"{BASE}/api/chat/memory/{sid}", timeout=30)  # 从干净的一段开始
    r1 = ask(Q1, sid)
    d1 = detail(sid)
    print(f"  答: {(r1.get('answer') or '')[:60]}…")
    check(d1 is not None, f"会话 {sid} 出现了")
    check(
        len(d1["messages"]) == 2 if d1 else False,
        "记下了 2 条（一问一答）",
        f"实际 {len(d1['messages']) if d1 else '—'} 条",
    )
    check(
        bool(d1) and d1["messages"][0]["text"] == Q1,
        "存的是**用户原话**，不是改写后的检索词",
    )
    check(bool(d1) and d1["title"] == Q1, f"标题取的是刚问的那句（「{d1['title'] if d1 else ''}」）")

    # ---- ③ 追问：同一段会话继续长，而且指代能接上 ----
    print("\n===== ③ 追问（指代接得上吗）=====")
    r2 = ask(Q2, sid)
    d2 = detail(sid)
    print(f"  答: {(r2.get('answer') or '')[:90]}…")
    check(
        len(d2["messages"]) == 4 if d2 else False,
        "记下了 4 条（同一段会话继续长）",
        f"实际 {len(d2['messages']) if d2 else '—'} 条",
    )
    check(
        r2.get("verdict") == "answer",
        f"追问没被拒答（verdict={r2.get('verdict')}）",
        "" if r2.get("verdict") == "answer" else "——这一条不过说明 condense 那一环没接上",
    )
    # 这条才是「多轮真的接上了」：verdict 不够——不接上时模型会拿不相关片段硬答，verdict 仍是 answer。
    condensed = (r2.get("trace") or {}).get("condensed_query")
    print(f"  改写: 「{Q2}」→「{condensed}」")
    check(bool(condensed), "指代被补全了（trace 里有 condensed_query）")
    check(
        "未找到" not in (r2.get("answer") or ""),
        "追问真的答上了（答的不是「资料中未找到」）",
        f"答的是「{(r2.get('answer') or '')[:30]}…」",
    )

    # ---- ④ 拒答那轮也要进历史 ----
    print("\n===== ④ 拒答也要进历史 =====")
    sid_r = "kb-sessionsmoke-bbbbbb"
    httpx.delete(f"{BASE}/api/chat/memory/{sid_r}", timeout=30)
    rr = ask(Q_REJECT, sid_r)
    dr = detail(sid_r)
    print(f"  verdict={rr.get('verdict')} · 答: {(rr.get('answer') or '')[:40]}")
    check(rr.get("verdict") == "no_knowledge", "这一问确实被拒答了（判据本身成立）")
    check(
        len(dr["messages"]) == 2 if dr else False,
        "拒答那轮也记了 2 条",
        f"实际 {len(dr['messages']) if dr else '—'} 条",
    )
    check(
        bool(dr) and dr["messages"][1]["text"] == (rr.get("answer") or ""),
        "历史里存的就是**用户在屏幕上看到的那句**（拒答文案，不是空）",
    )

    # ---- ⑤ 会污染 Redis 键的 session_id 要被挡在门口 ----
    print("\n===== ⑤ session_id 形状校验 =====")
    for bad in ["kb/a", "kb a", "x" * 65, ""]:
        resp = httpx.post(
            f"{BASE}/api/rag/ask/stream",
            json={"question": "你好", "session_id": bad},
            timeout=30,
        )
        check(resp.status_code == 422, f"「{bad[:12]}」被挡下（422）", f"实际 {resp.status_code}")

    print()
    if _failures:
        print(f"✗ {len(_failures)} 条没过：")
        for f in _failures:
            print(f"   · {f}")
        return 1
    print("✓ 全部判据通过")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
