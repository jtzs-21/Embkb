"""证据装箱：给送进 LLM 的上下文加字符预算，按排名装、装不下整条丢掉并计数（移植自 SuperMew pack_evidence，MIT License, Copyright (c) 2026 icey1287）。"""

import os
import threading
from dataclasses import dataclass

_SEPARATOR = "\n\n---\n\n"
_TRUNCATION_MARKER = "\n…[证据被上下文预算截断]"


def _positive_int_env(name: str, default: int) -> int:
    try:
        return max(int(os.getenv(name, str(default))), 1)
    except ValueError:
        return default


# 送进 LLM 的证据总预算；限制来自「上下文越长越易混进无关内容」，不是模型窗口。
TOTAL_BUDGET = _positive_int_env("EMBKB_EVIDENCE_CHAR_BUDGET", 20000)

# 单条上限取 2400（一个完整 L1 的尺寸），保证 L1 不被截断地通过。
PER_DOC_BUDGET = _positive_int_env("EMBKB_EVIDENCE_PER_DOC_CHARS", 2400)


@dataclass(frozen=True)
class EvidencePack:
    """装箱结果：文本 + 被丢/被截的统计。"""

    text: str
    documents: tuple[dict, ...]
    omitted_count: int   # 预算不够、整条丢掉的
    truncated_count: int  # 超过单条上限、被截断的
    characters: int


def _render(doc: dict, citation: int, per_doc: int | None) -> tuple[str, bool]:
    """把一条命中渲染成 `[n] 来源…` 的文本，必要时按单条上限截断。"""
    text = str(doc.get("text") or "")
    truncated = False
    if per_doc is not None and len(text) > per_doc:
        text = text[: max(per_doc - len(_TRUNCATION_MARKER), 0)] + _TRUNCATION_MARKER[:per_doc]
        truncated = True
    return _header(doc,citation)+text, truncated


def _header(doc: dict,citation: int) -> str:
    source = str(doc.get("source") or "未知来源")[:240]
    start,end = doc.get("page_start") or 0,doc.get("page_end") or 0
    page = f"；物理第{start}页" if start else ""
    if start and end > start: page = f"；物理第{start}-{end}页"
    return f"[{citation}]（来源:{source}{page}）"


def pack_evidence(
    hits: list[dict],
    *,
    total_budget: int = TOTAL_BUDGET,
    per_doc_budget: int | None = PER_DOC_BUDGET,
) -> EvidencePack:
    """按排名装箱，返回预算内的上下文；装不下的整条丢掉而不是截半条，一条都装不下时才截断第一条硬塞。"""
    selected: list[str] = []
    kept: list[dict] = []
    omitted = truncated = 0
    used = 0

    for doc in hits:
        citation = int(doc.get("citation_id") or len(selected) + 1)
        rendered, was_truncated = _render(doc, citation, per_doc_budget)
        need = len(rendered) + (len(_SEPARATOR) if selected else 0)
        if used + need > total_budget:
            omitted += 1
            continue
        selected.append(rendered)
        prefix = _header(doc,citation)
        body = rendered[len(prefix):]
        kept.append({**doc, "text": body, "citation_id": citation})
        used += need
        truncated += int(was_truncated)

    if not selected and hits:
        # 一条都装不下 → 截断第一条硬塞进去，总比给 LLM 一个空上下文强
        citation = int(hits[0].get("citation_id") or 1)
        rendered, _ = _render(hits[0], citation, total_budget)
        selected.append(rendered[:total_budget])
        prefix = _header(hits[0],citation)
        kept.append({**hits[0], "text": rendered[len(prefix):total_budget], "citation_id": citation})
        omitted = len(hits) - 1
        truncated = 1

    text = _SEPARATOR.join(selected)
    return EvidencePack(
        text=text,
        documents=tuple(kept),
        omitted_count=omitted,
        truncated_count=truncated,
        characters=len(text),
    )


class CitationRegistry:
    """为一轮并发工具调用分配稳定引用编号，并限制工具证据总量。"""

    def __init__(self, budget: int = TOTAL_BUDGET):
        self._remaining = budget
        self._ids: dict[tuple[str, str], int] = {}
        self._lock = threading.Lock()

    def pack(self, hits: list[dict]) -> EvidencePack:
        """装箱工具结果，重复片段沿用编号并扣除实际发送字符数。"""
        with self._lock:
            if self._remaining < 100:
                return EvidencePack("", (), len(hits), 0, 0)
            numbered = []
            for hit in hits:
                key = (str(hit.get("source") or ""), str(hit.get("chunk_id") or hit.get("text") or ""))
                citation = self._ids.setdefault(key, len(self._ids) + 1)
                numbered.append({**hit, "citation_id": citation})
            pack = pack_evidence(numbered, total_budget=self._remaining)
            self._remaining -= pack.characters
            return pack
