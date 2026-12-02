"""三层粒度判分：文档定位（doc）、来源定位（section）、原文证据命中（quote）。

判据直接取自题库字段：
  must_retrieve_sources —— "doc_id#章节"，声明这道题必须命中哪些来源（doc/section 层用）；
  supporting_passages   —— evidence.json 展开的逐字引文（quote 层用）。

召回率不是固定算某一层，而是"标注到哪一层，就以哪一层为 Gold Standard"：doc 层最宽泛，
section 层要求切片落在标注章节内，quote 层要求逐字包含标注引文。没有声明来源的题
（拒答/超范围）返回全 None，由 aggregate 剔出分母，避免用 0 分稀释指标。
"""

import math

from embkb.eval.sections import anchor_text, choose_span, chunk_in_body, doc_sections

METRICS = ("doc_hit", "doc_recall", "doc_precision", "doc_ndcg", "doc_mrr",
           "section_hit", "section_coverage", "evidence_hit", "evidence_coverage", "complete_evidence")
SOURCE_SEP = "#"


def sources_of(case: dict) -> list[str]:
    """题目声明必须命中的来源，去重保序；只带旧字段时从引文反推。"""
    sources = [source for source in dict.fromkeys(case.get("must_retrieve_sources") or []) if source]
    if sources:
        return sources
    derived = [f"{p['doc_id']}{SOURCE_SEP}{p.get('section') or ''}".rstrip(SOURCE_SEP) for p in case.get("supporting_passages") or []]
    return list(dict.fromkeys(derived))


def ndcg(hits: list, rel_docs: set, k: int) -> float:
    """以核心答案文档构造理想排序，同一文档只有首个切片获得增益。"""
    gained = set()
    dcg = 0.0
    for index, hit in enumerate(hits[:k]):
        source = hit["source"]
        if source in rel_docs and source not in gained:
            dcg += 1 / math.log2(index + 2)
        gained.add(source)
    ideal = sum(1 / math.log2(index + 2) for index in range(min(k, len(rel_docs))))
    return dcg / ideal if ideal else 0.0


def score_case(case: dict, hits: list[dict], k: int, sections: dict | None = None) -> dict:
    """按 doc → section → quote 三层判分；检索单元是切片。

    doc/section 层分母按 must_retrieve_sources 去重后的来源数，quote 层分母按逐字引文条数
    （同一章节的两句引文各算一条）。没有引文时 quote 三项返回 None，不当作 0 分。
    sections 可注入 {doc_id: 章节范围}，缺省从语料解析；章节标注对不上标题的来源不进
    section 层分母。
    """
    top = hits[:k]
    sources = sources_of(case)
    passages = case.get("supporting_passages") or []
    if not sources:
        if case.get("expected_behavior") == "answer":
            raise ValueError(f"可答题缺少 must_retrieve_sources，无法判分: {case.get('id')}")
        return {metric: None for metric in METRICS}
    direct = {source.split(SOURCE_SEP, 1)[0] for source in sources}
    positive = [hit for hit in top if hit["source"] in direct]
    covered = {hit["source"] for hit in positive}
    rank = next((index for index, hit in enumerate(top, 1) if hit["source"] in direct), None)
    if sections is None:
        sections = {doc_id: doc_sections(doc_id) for doc_id in direct}
    section_hits, section_total = 0, 0
    for source in sources:
        doc_id, _, locator = source.partition(SOURCE_SEP)
        span = choose_span(locator, sections.get(doc_id) or ())
        if span is None:
            continue
        section_total += 1
        if any(hit["source"] == doc_id and chunk_in_body(hit.get("text") or "", span) for hit in top):
            section_hits += 1
    hit_idx = set()
    for hit in top:
        text = anchor_text(hit.get("text") or "")
        for index, passage in enumerate(passages):
            if passage["doc_id"] == hit["source"] and anchor_text(passage["quote"]) in text:
                hit_idx.add(index)
    return {
        "doc_hit": float(bool(positive)),
        "doc_recall": len(covered) / len(direct),
        "doc_precision": len(positive) / len(top) if top else 0.0,
        "doc_ndcg": ndcg(hits, direct, k),
        "doc_mrr": 1 / rank if rank else 0.0,
        "section_hit": float(section_hits > 0) if section_total else None,
        "section_coverage": section_hits / section_total if section_total else None,
        "evidence_hit": float(bool(hit_idx)) if passages else None,
        "evidence_coverage": len(hit_idx) / len(passages) if passages else None,
        "complete_evidence": float(len(hit_idx) == len(passages)) if passages else None,
    }


def aggregate(rows: list[dict], k_list: list[int]) -> dict:
    """分别汇总有效测量和错误，只把有声明来源的题计入检索指标分母。"""
    valid = [row for row in rows if "error" not in row]
    scored = [row for row in valid if any(item["doc_hit"] is not None for item in row["metrics"].values())]
    result = {"questions": len(rows), "evaluated": len(valid), "errors": len(rows) - len(valid), "retrieval_questions": len(scored)}
    for k in k_list:
        summary = {}
        for metric in METRICS:
            values = [row["metrics"][str(k)][metric] for row in valid if row["metrics"][str(k)][metric] is not None]
            summary[metric] = sum(values) / len(values) if values else None
            summary[metric + "_n"] = len(values)
        domains = {}
        for row in scored:
            value = row["metrics"][str(k)]["doc_hit"]
            if value is not None:
                domains.setdefault(row["domain"], []).append(value)
        summary["domain_macro_doc_hit"] = sum(sum(values) / len(values) for values in domains.values()) / len(domains) if domains else None
        summary["domains"] = {domain: {"n":len(values), "doc_hit":sum(values) / len(values)} for domain, values in sorted(domains.items())}
        result[str(k)] = summary
    return result
