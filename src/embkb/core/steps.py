"""步骤帧的构造与计时：几条管线（rag/agentic/agent）共用同一帧格式，耗时由后端计算。"""

import time

ICON_RETRIEVE = "🔍"
ICON_RECALL_DONE = "🧱"
ICON_MERGE = "🧩"
ICON_RERANK = "✅"
ICON_COMPLEXITY = "🧭"
ICON_CLARIFY = "💬"
ICON_ROUTE_SIMPLE = "✅"
ICON_ROUTE_AGENTIC = "🔀"
ICON_GRADE = "📊"
ICON_GRADE_OK = "✅"
ICON_GRADE_BAD = "⚠️"
ICON_REFUSE = "⛔"
ICON_REWRITE = "✏️"
ICON_RERETRIEVE = "🔄"
ICON_GENERATE = "✍️"
ICON_ANSWER = "🎯"
ICON_WEB = "🌐"
ICON_THINK = "🧠"
ICON_TOOL = "🔧"
ICON_TOOL_DONE = "✅"
ICON_KB = "📚"


class StepEmitter:
    """给一条请求产步骤帧（elapsed_ms 自请求开始，stage_elapsed_ms 距上一步）；同一请求内调用天然串行，不加锁。"""

    def __init__(self) -> None:
        self._start = time.monotonic()
        self._last = self._start

    def __call__(self, icon: str, label: str, detail: str = "") -> dict:
        now = time.monotonic()
        frame = {
            "icon": icon,
            "label": label,
            "detail": detail,
            "elapsed_ms": int((now - self._start) * 1000),
            "stage_elapsed_ms": int((now - self._last) * 1000),
        }
        self._last = now
        return {"step": frame}


def stage_frame(step: str, payload: dict) -> tuple[str, str, str]:
    """把检索阶段的读数翻译成界面一行字，返回 (图标, 标题, 说明)，两条管线共用同一翻译。"""
    if step == "generating":
        return ICON_GENERATE, "正在生成回答...", f"证据 {payload.get('evidence_count', 0)} 条"
    if step == "searching":
        return ICON_RETRIEVE, "正在检索知识库...", "多轮检索（Agentic）"

    if step == "enhance":
        label = payload.get("label") or "问题改写"
        return ICON_REWRITE, f"{label}后检索", payload.get("query") or ""

    if step == "recall":
        n = payload.get("recall_count", 0)
        mode = payload.get("retrieval_mode") or "hybrid"
        if not n:
            return ICON_RECALL_DONE, "召回为空", "没有命中任何片段"
        # 报出"在哪一层召回"：检索打叶子层、merge 那步才报怎么往上并，层级数字从 chunk_id 读出而非写死。
        levels = payload.get("recall_levels") or []
        where = " · ".join(f"叶子层 L{x}" for x in levels) if levels else "叶子层"
        return ICON_RECALL_DONE, f"三级分块检索 · {where} 召回", f"候选 {n} · 模式: {mode}"

    if step == "merge":
        replaced = payload.get("auto_merge_replaced_chunks", 0)
        if not replaced:
            return ICON_MERGE, "父块合并", "本轮没有触发"
        return (
            ICON_MERGE,
            "父块合并完成",
            f"替换 {replaced} 块 · {payload.get('auto_merge_steps', 0)} 跳",
        )

    if step == "rerank":
        n = payload.get("rerank_candidate_count", 0)
        chars = payload.get("rerank_payload_characters", 0)
        return ICON_RERANK, f"重排完成，送入 {n} 条打分", f"载荷: {chars} 字"

    return "▶", step, ""
