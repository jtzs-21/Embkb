"""Compare uploaded versions and link changes to citations and labelled cases."""

import hashlib
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

import pymupdf

from embkb.eval.can_cases import CAN_CASES
from embkb.eval.dataset import all_cases, load_dataset
from embkb.eval.sections import anchor_text
from embkb.llm.memory import memory
from embkb.core.memory import content_to_text

MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 1600
MAX_EXTRACTED = 8_000_000
MAX_SECTIONS = 2500
HISTORY_LIMIT = 100
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
TERMS = re.compile(r"[a-z0-9_]+|[\u3400-\u9fff]+", re.I)


@dataclass(frozen=True)
class Section:
    title: str
    text: str
    start: int
    end: int
    digest: str
    visual_only: bool = False

    def public(self) -> dict:
        return {"title": self.title, "start": self.start, "end": self.end, "visual_only": self.visual_only,
                "preview": self.text[:450]}


@dataclass(frozen=True)
class Version:
    filename: str
    digest: str
    unit: str
    sections: list[Section]

    def public(self) -> dict:
        return {"filename": self.filename, "sha256": self.digest, "unit": self.unit, "sections": len(self.sections),
                "visual_only": sum(section.visual_only for section in self.sections)}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _text_sections(text: str) -> list[Section]:
    lines = text.splitlines()
    marks = [(0, "正文")]
    trail = []
    fence = ""
    for i, line in enumerate(lines):
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence):
                fence = ""
            continue
        match = HEADING.match(line) if not fence else None
        if match:
            level = len(match[1])
            while trail and trail[-1][0] >= level:
                trail.pop()
            trail.append((level, match[2].strip()))
            title = " › ".join(item[1] for item in trail)
            if i == 0:
                marks[0] = (0, title)
            else:
                marks.append((i, title))
    if len(marks) > MAX_SECTIONS:
        raise ValueError("文本包含过多章节")
    result = []
    for i, (start, title) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(lines)
        body = "\n".join(lines[start:end])
        result.append(Section(title, body, start + 1, end, _sha(body.encode())))
    return result


def _pdf_sections(data: bytes) -> list[Section]:
    try:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass or not document.page_count or document.page_count > MAX_PAGES:
                raise ValueError(f"PDF 需要可读取且不超过 {MAX_PAGES} 页")
            toc = sorted((page, level, title) for level, title, page in document.get_toc() if page > 0)
            current = []
            index = size = 0
            result = []
            for page in document:
                number = page.number + 1
                while index < len(toc) and toc[index][0] <= number:
                    _, level, title = toc[index]
                    while current and current[-1][0] >= level:
                        current.pop()
                    current.append((level, title[:160]))
                    index += 1
                body = page.get_text(sort=True).strip()
                size += len(body)
                if size > MAX_EXTRACTED:
                    raise ValueError("PDF 提取文本超过上限")
                if body:
                    signature = _sha(" ".join(body.split()).encode())
                else:
                    factor = 96 / max(1, page.rect.width, page.rect.height)
                    signature = _sha(page.get_pixmap(matrix=pymupdf.Matrix(factor, factor), colorspace=pymupdf.csGRAY).samples)
                title = " › ".join(item[1] for item in current) if current else f"第 {number} 页"
                result.append(Section(title, body, number, number, signature, visual_only=not body))
            return result
    except (pymupdf.FileDataError, RuntimeError) as exc:
        raise ValueError("无法读取 PDF") from exc


def load_version(filename: str, data: bytes) -> Version:
    filename = Path(filename.replace("\\", "/")).name
    if not data or len(data) > MAX_BYTES:
        raise ValueError("文件须非空且不超过 20 MiB")
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return Version(filename, _sha(data), "page", _pdf_sections(data))
    if suffix not in {".md", ".txt"}:
        raise ValueError("支持 PDF、Markdown 和 UTF-8 文本")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("文本文件需要 UTF-8 编码") from exc
    if not text.strip() or len(text) > MAX_EXTRACTED:
        raise ValueError("文本须非空，并且在提取上限内")
    return Version(filename, _sha(data), "line", _text_sections(text))


def changes_between(before: Version, after: Version) -> list[dict]:
    if before.unit != after.unit:
        raise ValueError("请比较两份同类文件：PDF 对 PDF，文本对文本")
    if before.unit == "page":
        match = SequenceMatcher(None, [s.digest for s in before.sections], [s.digest for s in after.sections])
        pairs = [(kind, before.sections[i:j], after.sections[k:l]) for kind, i, j, k, l in match.get_opcodes()
                 if kind != "equal"]
    else:
        def keyed(sections):
            seen = {}
            result = {}
            for section in sections:
                title = anchor_text(section.title)
                seen[title] = seen.get(title, 0) + 1
                result[(title, seen[title])] = section
            return result
        old, new = keyed(before.sections), keyed(after.sections)
        pairs = []
        for key in dict.fromkeys((*old, *new)):
            prior, updated = old.get(key), new.get(key)
            if prior and updated and prior.digest == updated.digest:
                continue
            pairs.append(("replace" if prior and updated else "delete" if prior else "insert",
                          [prior] if prior else [], [updated] if updated else []))
    return [{"id": f"C{index}", "kind": kind, "before": old, "after": new}
            for index, (kind, old, new) in enumerate(pairs, 1)]


def _same_source(left: str, right: str) -> bool:
    return left.strip().replace("\\", "/").casefold() == right.strip().replace("\\", "/").casefold()


def _located(change: dict, page_start: int | None, page_end: int | None, excerpt: str, unit: str) -> bool:
    if unit == "page" and page_start:
        return any(page_start <= section.start <= (page_end or page_start) for section in change["before"])
    normalized = anchor_text(excerpt)
    return bool(normalized and any(
        anchor_text(section.title.split(" › ")[-1]) in normalized or
        (len(normalized) >= 12 and normalized[:120] in anchor_text(section.text))
        for section in change["before"]
    ))


def affected_history(changes: list[dict], source: str, revision: str, baseline_index: str, unit: str) -> tuple[list[dict], bool]:
    sessions = memory.list_sessions(kind="kb")
    found = []
    for session in sessions[:HISTORY_LIMIT]:
        history = memory.get_history(session["session_id"])
        question = ""
        for item in history:
            if item.type == "human":
                question = content_to_text(item.content)
                continue
            replay = item.additional_kwargs.get("rag_replay") or {}
            trace = replay.get("trace") or {}
            if baseline_index and trace.get("index_generation") != baseline_index:
                continue
            for cite in replay.get("citations", []):
                if not _same_source(source, cite["source"]) or (revision and cite.get("source_revision") != revision):
                    continue
                ids = [change["id"] for change in changes if _located(
                    change, cite.get("page_start"), cite.get("page_end"), cite.get("text") or "", unit,
                )]
                if ids or not cite.get("page_start") and any(change["before"] for change in changes):
                    found.append({"session_id": session["session_id"], "question": question[:400],
                                  "citation": cite.get("citation_id"), "change_ids": ids,
                                  "match": "located" if ids else "source_only"})
    return found, len(sessions) > HISTORY_LIMIT


@lru_cache(maxsize=1)
def impact_cases() -> dict[str, dict]:
    return {case["id"]: case for case in (*all_cases(load_dataset()), *CAN_CASES)}


def affected_cases(changes: list[dict], source: str, unit: str) -> list[dict]:
    result = []
    for case in impact_cases().values():
        passages = [item for item in case["supporting_passages"] if _same_source(source, item["doc_id"])]
        ids = [change["id"] for change in changes if any(
            _located(change, item.get("page"), item.get("page"), item["section"], unit) or
            _located(change, None, None, item["quote"], unit) for item in passages
        )]
        if ids:
            result.append({"id": case["id"], "question": case["question"], "change_ids": ids})
    return result


def _tokens(text: str) -> set[str]:
    result = set()
    for token in TERMS.findall(text.lower()):
        if token.isascii():
            result.add(token)
        else:
            result.update(token[i:i + 2] for i in range(max(1, len(token) - 1)))
    return result


def candidate_hits(case: dict, candidate: Version, source: str, k: int = 5) -> list[dict]:
    query = _tokens(case.get("retrieval_query") or case["question"])
    ranked = []
    for section in candidate.sections:
        for start in range(0, len(section.text), 900):
            excerpt = section.text[max(0, start - 120):start + 1080]
            score = sum(len(token) for token in query & _tokens(section.title + "\n" + excerpt))
            if score:
                ranked.append((score, section, excerpt))
    ranked.sort(key=lambda item: -item[0])
    hits = []
    for score, section, excerpt in ranked[:k]:
        location = {"page_start": section.start, "page_end": section.end} if candidate.unit == "page" else {}
        hits.append({"source": source, "source_section": section.title, "text": excerpt, "score": score, **location})
    return hits


def report_impact(before: Version, after: Version, source: str, revision: str, baseline_index: str) -> dict:
    changes = changes_between(before, after)
    history, limited = affected_history(changes, source, revision, baseline_index, before.unit)
    return {
        "source": source, "baseline": before.public(), "candidate": after.public(),
        "changes": [{**change, "before": [item.public() for item in change["before"]],
                     "after": [item.public() for item in change["after"]]} for change in changes],
        "history": history, "history_limited": limited, "cases": affected_cases(changes, source, before.unit),
    }
