"""doc_id#sec 级对齐：把 markdown 语料解析成标题正文范围，供评测判定切片是否落在标注章节内。

标注锚点是 doc_id + section + quote（原文引文），不是 chunk_id：切分策略变化时
题库不用重标，命中判定靠"切片正文包含于章节正文 / 章节正文包含引文"的包含关系完成。
"""

import re
from functools import lru_cache

_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)


def anchor_text(text: str) -> str:
    """规范化切分和PDF提取造成的空白及不可见字符差异。"""
    import html
    import unicodedata
    text = unicodedata.normalize("NFKC", html.unescape(text)).lower()
    return re.sub(r"[\s\u200b-\u200f\ufeff\u202a-\u202e\ue000-\uf8ff]+", "", text)


def parse_sections(text: str) -> list[dict]:
    """按 markdown 标题切分章节：每个标题的正文含其子标题，止于同级或更高级标题。"""
    marks = [(match.start(), len(match.group(1)), match.group(2).strip())
             for match in _HEADING.finditer(text)]
    result = []
    for index, (start, level, title) in enumerate(marks):
        end = len(text)
        for next_start, next_level, _ in marks[index + 1:]:
            if next_level <= level:
                end = next_start
                break
        result.append({"title": anchor_text(title), "body": anchor_text(text[start:end])})
    return result


def choose_span(label: str, sections) -> dict | None:
    """按章节标注选正文范围：标题完全相等优先，其次前缀互相包含；对不上返回 None。"""
    target = anchor_text(label)
    if not target:
        return None
    for span in sections:
        if span["title"] and span["title"] == target:
            return span
    for span in sections:
        if span["title"] and (span["title"].startswith(target) or target.startswith(span["title"])):
            return span
    return None


def chunk_in_body(chunk_text: str, span: dict, probe: int = 120) -> bool:
    """切片落在标注章节内的判定，按可靠性排序：
    1. 切片正文里含章节标题——切分器给每个叶子块前置了所属章节标题（中文标题增强），
       这是最直接的 doc_id#sec 归属信号；
    2. 切片整段或开头若干字符包含于章节正文——覆盖没有标题前缀的 L1/L2 块与
       合并到父级的命中，以及标注的是父章节、切片来自其子章节的情形。
    """
    text = anchor_text(chunk_text)
    if not text or not span:
        return False
    title, body = span["title"], span["body"]
    if title and title in text:
        return True
    return text in body or text[:probe] in body


@lru_cache(maxsize=512)
def doc_sections(doc_id: str) -> tuple:
    """缓存语料文档的章节范围；文件不存在返回空，调用方按"章节不可判定"处理。"""
    from embkb.eval.dataset import CORPUS_DIR  # 延迟导入避免环
    try:
        text = (CORPUS_DIR / doc_id).read_text(encoding="utf-8")
    except OSError:
        return ()
    return tuple(parse_sections(text))
