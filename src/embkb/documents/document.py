import hashlib
import io
import logging
import re
import tempfile
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from bisect import bisect_right
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter

# 近似去重使用 MinHash + LSH；未安装时自动降级为仅精确去重
try:
    from datasketch import MinHash, MinHashLSH
    _HAS_DATASKETCH = True
except ImportError:
    _HAS_DATASKETCH = False


logger = logging.getLogger(__name__)

CHUNK_SIZE = 320
CHUNK_OVERLAP = 60

L1_SIZE = max(800, CHUNK_SIZE * 3)
L1_OVERLAP = max(160, CHUNK_OVERLAP * 3)
L2_SIZE = max(480, CHUNK_SIZE * 2)
L2_OVERLAP = max(100, CHUNK_OVERLAP * 2)
L3_SIZE = max(320, CHUNK_SIZE)
L3_OVERLAP = max(60, CHUNK_OVERLAP)

MIN_CHUNK_CHARS = 80
MIN_DOC_CHARS = 400

# 跨页模板行检测：行出现页数占比 >= 该阈值判为页眉页脚/水印
BOILERPLATE_PAGE_RATIO = 0.6
# 只统计长度在 [4, 80] 的行，过短是页码、过长是正文
BOILERPLATE_MIN_LEN = 4
BOILERPLATE_MAX_LEN = 80
# 少于此页数的文档不做跨页统计：2~3 页里重复出现的短行多半是正文，不是页眉
BOILERPLATE_MIN_PAGES = 3
BOILERPLATE_MIN_HITS = 3
# 兜底保险：若清理掉的字符占比超过这个值，说明判错了（把正文当模板行），整套清理放弃
MAX_BOILERPLATE_REMOVAL = 0.25

# 编号标题/负责人字段这类「启发式标题」的最大长度，超了就当成正文，别让它污染标题路径
HEADING_MAX_CHARS = 40

# 近似去重：MinHash Jaccard 阈值与 num_perm
DEDUPE_THRESHOLD = 0.85
DEDUPE_NUM_PERM = 128
# 字符 n-gram 长度，中文短块用 3 比较稳
DEDUPE_NGRAM = 3

MAX_DUPLICATE_RATIO = 0.20        # 输入侧 L3 重复率超过 20% 告警
MAX_LOW_DENSITY_RATIO = 0.30      # 低信息密度 L3 占比超过 30% 告警
LOW_DENSITY_THRESHOLD = 0.35      # 单块「非文字字符占比」超过此值即判为低信息密度
MIN_PREFLIGHT_SCORE = 60          # 就绪分低于 60 抛异常（拒收）


_BASE_SEPARATORS = ["\n\n", "。", "！", "？", "\n", "，", "、", " ", ""]
_MD_SEPARATORS = ["```\n", *_BASE_SEPARATORS]

_WORD_CHAR_RE = re.compile(r"[\w\u4e00-\u9fff]")
_CODE_STRUCT_RE = re.compile(r"[{}\[\]()<>;=+#\\|/]")
_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)


# 中国大陆手机号：1 开头，第二位 3-9，共 11 位
_PII_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
# 18 位身份证：17 位数字 + 数字或 X
_PII_ID_CARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
# 银行卡：16-19 位连续数字，且能通过 Luhn 校验（在函数内二次判断）
_PII_BANK_CARD = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
_PII_EMAIL = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")


def _luhn_check(number: str) -> bool:
    digits = [int(d) for d in number]
    checksum = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def _id_card_checksum_valid(id_num: str) -> bool:
    """18 位身份证校验位简单校验；校验失败不脱敏，避免误伤普通长数字。"""
    if len(id_num) != 18:
        return False
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    check_map = "10X98765432"
    try:
        total = sum(int(id_num[i]) * weights[i] for i in range(17))
    except ValueError:
        return False
    return check_map[total % 11] == id_num[-1].upper()


def _id_card_looks_real(id_num: str) -> bool:
    """校验位不对但地区码+生日结构合法的也按身份证处理（防止漏掉打错一位的号）。"""
    if len(id_num) != 18 or not id_num[:17].isdigit():
        return False
    birth = id_num[6:14]
    if not birth.isdigit():
        return False
    year, month, day = int(birth[:4]), int(birth[4:6]), int(birth[6:8])
    return 1940 <= year <= 2020 and 1 <= month <= 12 and 1 <= day <= 31


def _mask_middle(s: str, keep_left: int = 3, keep_right: int = 4) -> str:
    if len(s) <= 2:
        return "*" * len(s)
    if len(s) <= keep_left + keep_right:
        return s[0] + "*" * (len(s) - 2) + s[-1]
    return s[:keep_left] + "*" * (len(s) - keep_left - keep_right) + s[-keep_right:]


def _redact_pii(text: str) -> tuple[str, int]:
    """分块前对全文脱敏（邮箱→身份证→银行卡→手机号），返回 (脱敏后文本, 命中数)。"""
    hits = 0

    def _email_sub(m):
        nonlocal hits
        hits += 1
        local, domain = m.group(0).split("@", 1)
        return f"{local[:2]}***@{domain}"

    text = _PII_EMAIL.sub(_email_sub, text)

    def _id_sub(m):
        nonlocal hits
        raw = m.group(0)
        if _id_card_checksum_valid(raw) or _id_card_looks_real(raw):
            hits += 1
            return _mask_middle(raw, 4, 4)
        return raw

    text = _PII_ID_CARD.sub(_id_sub, text)

    def _bank_sub(m):
        nonlocal hits
        if _luhn_check(m.group(0)):
            hits += 1
            return _mask_middle(m.group(0), 4, 4)
        return m.group(0)

    text = _PII_BANK_CARD.sub(_bank_sub, text)

    def _phone_sub(m):
        nonlocal hits
        hits += 1
        return _mask_middle(m.group(0), 3, 4)

    text = _PII_PHONE.sub(_phone_sub, text)
    return text, hits


@dataclass(frozen=True, slots=True)
class Chunk:
    text: str
    chunk_id: str
    parent_id: str
    root_id: str
    level: int
    page_start: int = 0
    page_end: int = 0
    # 在 parent.text 中定位用的原文：L3 加了标题路径后 text 已非原串，页码定位只认它。
    anchor: str = ""


def _chunk_id(doc_key: str, level: int, index: int) -> str:
    return f"{doc_key}-L{level}-{index}"


def _get_section_re(numbered: str | None) -> re.Pattern:
    """标题行候选正则；``numbered`` 传 None 表示不认「1./1.1」这类数字编号标题。"""
    # 负责人字段要求带冒号，避免正文中任意含"负责人"的句子被误判为标题
    alternatives = [
        r"第[一二三四五六七八九十百]+章.*",
        r"#{1,6}\s.*",
        r".*?(?:主开发人员|主研发人员|负责人)\s*[:：]\s*\S.*",
    ]
    if numbered:
        alternatives.insert(0, numbered)
    return re.compile(r"(?m)^(?:" + "|".join(alternatives) + r")$")


def load_and_split_document(file_bytes: bytes, filename: str) -> list[Chunk]:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return _load_pdf_document(file_bytes, filename)

    text = _load_text(file_bytes, ext)
    text = unicodedata.normalize("NFKC", text)
    text, _ = _redact_pii(text)
    text = _clean_text(text)
    doc_key = hashlib.sha1(filename.encode("utf-8")).hexdigest()[:8]
    chunks = _structure_aware_split(text, doc_key, is_markdown=(ext == ".md"))
    _ensure_not_thin(chunks, filename)
    chunks, dedupe = _dedupe_chunks(chunks)
    _preflight_report(chunks, filename, dedupe)
    return chunks


def _load_pdf_document(file_bytes: bytes, filename: str) -> list[Chunk]:
    pages = [unicodedata.normalize("NFKC", page) for page in _load_pdf_pages(file_bytes)]

    # 第一道闸：跨页模板行检测与剥离（在拼接全文之前做，保留页结构）
    boilerplate = _detect_boilerplate_lines(pages)
    pages = _strip_boilerplate_pages(pages, boilerplate, filename)

    # 第二道闸：PII 脱敏（逐页做，等价于分块前全文做）
    redacted_pages = []
    total_pii_hits = 0
    for page in pages:
        redacted, hits = _redact_pii(page)
        redacted_pages.append(redacted)
        total_pii_hits += hits

    # 关键：逐页清洗后再算 offsets，保证 find 与 bisect 用的是同一份文本
    pages = [_clean_text(page) for page in redacted_pages]

    offsets, offset = [], 0
    for page in pages:
        offsets.append(offset)
        offset += len(page) + 2
    text = "\n\n".join(pages)

    doc_key = hashlib.sha1(filename.encode("utf-8")).hexdigest()[:8]
    chunks = _structure_aware_split(text, doc_key)
    _ensure_not_thin(chunks, filename)
    chunks, dedupe = _dedupe_chunks(chunks)
    chunks = _attach_pages(chunks, text, offsets)
    _preflight_report(chunks, filename, dedupe, pii_hits=total_pii_hits)
    return chunks


def _normalize_boilerplate_line(line: str) -> str:
    """把候选行的数字抹成 #，让「第 1 页 / 第 2 页」这类只差数字的行能合并计数。"""
    s = line.strip()
    s = re.sub(r"\d+", "#", s)
    s = re.sub(r"#[-/]#[-/]#", "#-#-#", s)
    return s


def _detect_boilerplate_lines(pages: list[str], threshold: float = BOILERPLATE_PAGE_RATIO) -> set[str]:
    """统计短行的出现页数，命中页占比达标即判为页眉页脚/水印，返回归一化后的行集合。"""
    if len(pages) < BOILERPLATE_MIN_PAGES:
        return set()
    counter: Counter[str] = Counter()
    for page in pages:
        seen_on_this_page = set()
        for line in page.splitlines():
            stripped = line.strip()
            if BOILERPLATE_MIN_LEN <= len(stripped) <= BOILERPLATE_MAX_LEN:
                normalized = _normalize_boilerplate_line(stripped)
                if normalized not in seen_on_this_page:
                    counter[normalized] += 1
                    seen_on_this_page.add(normalized)
    total = len(pages)
    return {
        line for line, hits in counter.items()
        if hits >= BOILERPLATE_MIN_HITS and hits / total >= threshold
    }


def _strip_boilerplate(page: str, boilerplate: set[str]) -> str:
    if not boilerplate:
        return page
    kept = []
    for line in page.splitlines():
        normalized = _normalize_boilerplate_line(line.strip())
        if normalized in boilerplate:
            continue
        kept.append(line)
    return "\n".join(kept)


def _strip_boilerplate_pages(pages: list[str], boilerplate: set[str], filename: str = "") -> list[str]:
    """按检出的模板行清理各页；清理量过大说明判错了，整体放弃而不是把正文删光。"""
    if not boilerplate:
        return pages
    stripped = [_strip_boilerplate(page, boilerplate) for page in pages]
    before = sum(len(page) for page in pages)
    after = sum(len(page) for page in stripped)
    removed = (before - after) / before if before else 0.0
    if removed > MAX_BOILERPLATE_REMOVAL:
        # 归一化会把「只差数字」的正文/标题并成同一行，重复排版的手册最容易在这里被判错
        logger.warning(
            "%s: 模板行清理会删掉 %.0f%% 的字符（> %.0f%%），判定不可信，已放弃清理",
            filename or "<pdf>", removed * 100, MAX_BOILERPLATE_REMOVAL * 100,
        )
        return pages
    return stripped


def _ngram_tokens(text: str, k: int = DEDUPE_NGRAM) -> set[str]:
    """字符 n-gram 集合，中文不依赖分词，短块也能稳定出特征。"""
    text = re.sub(r"\s+", "", text)
    if len(text) <= k:
        return {text}
    return {text[i:i + k] for i in range(len(text) - k + 1)}


@dataclass(frozen=True, slots=True)
class DedupeStats:
    """去重的输入侧统计（删之前算，删完再算恒为 0）。"""

    total_leaves: int = 0
    exact_removed: int = 0
    near_removed: int = 0

    @property
    def removed(self) -> int:
        return self.exact_removed + self.near_removed

    @property
    def duplicate_ratio(self) -> float:
        return self.removed / self.total_leaves if self.total_leaves else 0.0


def _dedupe_chunks(chunks: list[Chunk]) -> tuple[list[Chunk], DedupeStats]:
    """对 L3 做精确 + 近似（MinHash+LSH）去重，返回 (剩余块, 输入侧统计)；L1/L2 不动。"""
    leaves = [c for c in chunks if c.level == 3]
    if not leaves:
        return chunks, DedupeStats()

    def _comparable(chunk: Chunk) -> str:
        return chunk.anchor or chunk.text

    seen_hashes: set[str] = set()
    exact_dup_ids: set[str] = set()
    for c in leaves:
        normalized = re.sub(r"\s+", "", _comparable(c))
        h = hashlib.sha1(normalized.encode("utf-8")).hexdigest()
        if h in seen_hashes:
            exact_dup_ids.add(c.chunk_id)
        else:
            seen_hashes.add(h)

    near_dup_ids: set[str] = set()
    if _HAS_DATASKETCH and len(leaves) > 1:
        lsh = MinHashLSH(threshold=DEDUPE_THRESHOLD, num_perm=DEDUPE_NUM_PERM)
        mh_by_id: dict[str, MinHash] = {}
        for c in leaves:
            if c.chunk_id in exact_dup_ids:
                continue
            mh = MinHash(num_perm=DEDUPE_NUM_PERM)
            # update_batch 一次调用算完所有 n-gram，比逐条 update 快 5 倍以上
            mh.update_batch([t.encode("utf-8") for t in _ngram_tokens(_comparable(c))])
            mh_by_id[c.chunk_id] = mh

        # 预建字典，避免 _by_id 线性扫描带来的 O(n² log n)
        id_to_chunk = {c.chunk_id: c for c in leaves}
        # 按长度降序插入：长块先占坑，短块被判重时丢掉短块，保留信息量更大的
        ordered = sorted(mh_by_id.items(), key=lambda kv: len(_comparable(id_to_chunk[kv[0]])), reverse=True)
        for cid, mh in ordered:
            if lsh.query(mh):
                near_dup_ids.add(cid)
                continue
            lsh.insert(cid, mh)

    drop_ids = exact_dup_ids | near_dup_ids
    stats = DedupeStats(
        total_leaves=len(leaves),
        exact_removed=len(exact_dup_ids),
        near_removed=len(near_dup_ids),
    )
    if not drop_ids:
        return chunks, stats

    # 保留的 L3 如果其 parent L2 下所有 L3 都被删了，parent 仍保留（它是合并上下文，不是索引单元）
    return [c for c in chunks if c.chunk_id not in drop_ids], stats


def _low_density_ratio(text: str) -> float:
    """低信息密度：非字母数字汉字字符占比。模板话术、符号堆砌占比高。"""
    non_ws = re.sub(r"\s", "", text)
    if not non_ws:
        return 1.0
    word_chars = len(_WORD_CHAR_RE.findall(non_ws))
    return 1.0 - word_chars / len(non_ws)


def _preflight_report(
    chunks: list[Chunk],
    filename: str,
    stats: DedupeStats | None = None,
    pii_hits: int = 0,
) -> float:
    """入库前量化门禁（重复率/低密度/标题路径覆盖），返回 0-100 分，低于阈值抛 ValueError。"""
    leaves = [c for c in chunks if c.level == 3]
    if not leaves:
        raise ValueError(f"{filename}: 没有 L3 叶子块，无法入库")

    total = len(leaves)
    duplicate_ratio = stats.duplicate_ratio if stats else 0.0

    low_density = sum(1 for c in leaves if _low_density_ratio(c.text) > LOW_DENSITY_THRESHOLD)
    low_density_ratio = low_density / total

    # 仅在检测到标题的文档中计算标题路径覆盖。
    with_path = sum(1 for c in leaves if c.anchor and c.anchor != c.text)
    missing_path = 0 if with_path == 0 else total - with_path
    missing_path_ratio = missing_path / total

    score = 100.0
    score -= min(30, duplicate_ratio * 100)            # 20% 重复就开始明显扣
    score -= min(20, low_density_ratio * 100 * 0.8)
    score -= min(15, missing_path_ratio * 15)
    score = max(0, round(score, 1))

    if pii_hits:
        logger.info("%s: 分块前脱敏命中 %d 处 PII", filename, pii_hits)

    if score < MIN_PREFLIGHT_SCORE:
        raise ValueError(
            f"{filename}: 预检未通过（{score} 分）"
            f" 重复率={duplicate_ratio:.1%} 低密度={low_density_ratio:.1%}"
            f" 缺标题路径={missing_path}/{total} PII命中={pii_hits}"
        )

    if duplicate_ratio > MAX_DUPLICATE_RATIO or low_density_ratio > MAX_LOW_DENSITY_RATIO:
        logger.warning(
            "%s: 预检分数偏低（%s），重复率=%.1f%% 低密度=%.1f%%",
            filename, score, duplicate_ratio * 100, low_density_ratio * 100,
        )
    else:
        logger.info(
            "%s: 预检通过（%s 分）叶块=%d 重复率=%.1f%% 低密度=%.1f%%",
            filename, score, total, duplicate_ratio * 100, low_density_ratio * 100,
        )
    return score


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_NUMBERED_HEADING_RE = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+(.+)$")
# md 是否用 # 标题：用了就别再认「1. xxx」，那是有序列表
_MD_HEADING_LINE_RE = re.compile(r"(?m)^#{1,6}\s+\S")
# 启发式标题不能以这些结尾，否则是句子的收尾标点，正文而非标题
_TITLE_TAIL = ("。", "．", "，", ",", "；", ";", "、", "：", ":")


def _looks_like_heading_title(title: str) -> bool:
    """启发式标题（数字编号 / 负责人字段）的合理性判断：太长或带句末标点的当正文。"""
    if not title or len(title) > HEADING_MAX_CHARS:
        return False
    return not title.endswith(_TITLE_TAIL)


def _sections_with_path(text: str, is_markdown: bool) -> list[tuple[str, str]]:
    """按标题行切节并用标题栈维护完整路径，返回 [(完整路径, 正文)]；无标题则整篇一节。"""
    if is_markdown:
        # Markdown 有标题时，有序列表继续作为正文。
        numbered = None if _MD_HEADING_LINE_RE.search(text) else r"\d+\.\s+[^\d\n\s].*"
    else:
        numbered = r"\d+(?:\.\d+)+\.?\s+[^\d\n\s].*"
    section_re = _get_section_re(numbered)

    sections: list[tuple[str, str]] = []
    prev_end = 0
    stack: list[tuple[int, str]] = []  # (level, title)

    for match in section_re.finditer(text):
        heading = _heading_level_and_title(match.group(0).strip())
        if heading is None:
            continue  # 候选被判定为正文（如有序列表项），当普通段落留在本节里
        if prev_end or match.start() > 0:
            body = text[prev_end:match.start()]
            if body.strip():
                path = " > ".join(t for _, t in stack) if stack else ""
                sections.append((path, body))
        level, title = heading
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        prev_end = match.start()

    body = text[prev_end:]
    if body.strip():
        path = " > ".join(t for _, t in stack) if stack else ""
        sections.append((path, body))
    return sections


def _heading_level_and_title(raw: str) -> tuple[int, str] | None:
    """把一个候选标题行解析成 (层级, 标题)；判定为正文时返回 None。"""
    m = _HEADING_RE.match(raw)
    if m:
        return len(m.group(1)), m.group(2).strip()
    m = _NUMBERED_HEADING_RE.match(raw)
    if m:
        title = m.group(2).strip()
        if not _looks_like_heading_title(title):
            return None
        return m.group(1).count(".") + 1, title
    if raw.startswith("第") and "章" in raw:
        return 1, raw.strip()
    title = raw.strip().lstrip("#").strip()
    if not _looks_like_heading_title(title):
        return None
    return 2, title


def _with_title_path(chunk: str, path: str) -> str:
    """把标题路径前置到叶子块首；块首若是这条路径最后一级的标题行，用路径替掉它。"""
    path = path.strip()
    if not path:
        return chunk
    first, sep, rest = chunk.partition("\n")
    head_line = first.strip()
    # 只处理「块首确实是一行标题」的情况；正文首行恰好以标题开头时不能乱删
    looks_heading = bool(
        _HEADING_RE.match(head_line)
        or _NUMBERED_HEADING_RE.match(head_line)
        or (head_line.startswith("第") and "章" in head_line)
    )
    if looks_heading and sep and rest.strip():
        last = path.split(" > ")[-1].strip()
        head = head_line.lstrip("# ").strip()
        if last and (head == last or last.startswith(head) or head.startswith(last)):
            chunk = rest.lstrip("\n")
    return f"{path}\n{chunk}"


def _structure_aware_split(
    text: str, doc_key: str, is_markdown: bool = False
) -> list[Chunk]:
    separators = _MD_SEPARATORS if is_markdown else _BASE_SEPARATORS
    l1_splitter = RecursiveCharacterTextSplitter(
        chunk_size=L1_SIZE, chunk_overlap=L1_OVERLAP, separators=separators,
    )
    l2_splitter = RecursiveCharacterTextSplitter(
        chunk_size=L2_SIZE, chunk_overlap=L2_OVERLAP, separators=separators,
    )
    l3_splitter = RecursiveCharacterTextSplitter(
        chunk_size=L3_SIZE, chunk_overlap=L3_OVERLAP, separators=separators,
    )

    chunks: list[Chunk] = []
    l1_i = l2_i = l3_i = 0

    for path, sec in _sections_with_path(text, is_markdown):
        for l1_text in l1_splitter.split_text(sec):
            l1_text = l1_text.strip()
            if len(l1_text) < MIN_CHUNK_CHARS:
                continue
            l1_id = _chunk_id(doc_key, 1, l1_i)
            l1_i += 1
            chunks.append(Chunk(text=l1_text, chunk_id=l1_id, parent_id="",
                                root_id=l1_id, level=1, anchor=l1_text))

            for l2_text in l2_splitter.split_text(l1_text):
                l2_text = l2_text.strip()
                if len(l2_text) < MIN_CHUNK_CHARS:
                    continue
                l2_id = _chunk_id(doc_key, 2, l2_i)
                l2_i += 1
                chunks.append(Chunk(text=l2_text, chunk_id=l2_id, parent_id=l1_id,
                                    root_id=l1_id, level=2, anchor=l2_text))

                for l3_text in l3_splitter.split_text(l2_text):
                    l3_text = l3_text.strip()
                    if len(l3_text) < MIN_CHUNK_CHARS:
                        continue
                    l3_id = _chunk_id(doc_key, 3, l3_i)
                    l3_i += 1
                    chunks.append(Chunk(
                        text=_with_title_path(l3_text, path),
                        chunk_id=l3_id, parent_id=l2_id,
                        root_id=l1_id, level=3,
                        anchor=l3_text,
                    ))
    return chunks


def _ensure_not_thin(chunks: list[Chunk], filename: str) -> None:
    total = sum(len(chunk.text) for chunk in chunks if chunk.level == 3)
    if total < MIN_DOC_CHARS:
        raise ValueError(f"内容过薄（有效正文仅 {total} 字），不入库")


def _attach_pages(chunks: list[Chunk], text: str, offsets: list[int]) -> list[Chunk]:
    positions, previous, result = {}, {}, []
    by_id = {chunk.chunk_id: chunk for chunk in chunks}
    for chunk in chunks:
        parent = by_id.get(chunk.parent_id)
        start_at = previous.get(chunk.parent_id, -1) + 1
        container = parent.text if parent else text
        # 用 anchor 定位；L3 的 text 已加标题路径前缀，直接 find 会失败
        needle = chunk.anchor or chunk.text
        local = container.find(needle, start_at)
        parent_start = positions.get(chunk.parent_id, 0) if parent else 0
        if local < 0 or parent_start < 0:
            positions[chunk.chunk_id] = -1
            result.append(chunk)
            continue
        previous[chunk.parent_id] = local
        start = parent_start + local
        positions[chunk.chunk_id] = start
        result.append(replace(
            chunk,
            page_start=bisect_right(offsets, start),
            page_end=bisect_right(offsets, start + len(needle) - 1),
        ))
    return result


def _clean_text(text: str) -> str:
    text = re.sub(r"[\u200b-\u200d\ufeff\u200f\u202a-\u202e]", "", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"[\ue000-\uf8ff]", "", text)
    text = text.encode("utf-8", "ignore").decode("utf-8", "ignore")
    text = _strip_noise_lines(text)
    # 空格/空行压缩必须在去噪之后、且 fence-aware：代码块内缩进不压
    text = _compress_whitespace_fence_aware(text)
    return text.strip()


def _strip_noise_lines(text: str) -> str:
    kept: list[str] = []
    in_fence = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            kept.append(line)
            continue
        if in_fence or not stripped:
            kept.append(line)
            continue
        if not _WORD_CHAR_RE.search(stripped) and not _CODE_STRUCT_RE.search(stripped):
            continue
        dot_count = stripped.count(".") + stripped.count("·") + stripped.count("…") + stripped.count("．")
        if dot_count >= 4 and dot_count / len(stripped) > 0.2:
            continue
        if re.search(r"[.·…．]{4,}\s*\d*$", stripped):
            continue
        if len(stripped) <= 2 and not _CODE_STRUCT_RE.search(stripped):
            continue
        kept.append(line)
    # 这里不做全局 \n{3,} 压缩，交给 _compress_whitespace_fence_aware 做 fence-aware 压缩
    return "\n".join(kept).strip()


def _compress_whitespace_fence_aware(text: str) -> str:
    parts: list[str] = []
    last = 0
    for m in _FENCE_RE.finditer(text):
        parts.append(_compress_plain(text[last:m.start()]))
        parts.append(m.group(0))  # 围栏内原样保留
        last = m.end()
    parts.append(_compress_plain(text[last:]))
    return "".join(parts)


def _compress_plain(s: str) -> str:
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s


def _load_text(file_bytes: bytes, ext: str) -> str:
    if ext == ".csv":
        # 国内导出的 CSV 常是 GBK/GB18030，直接 utf-8 会得到一堆替换符
        try:
            return file_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return file_bytes.decode("gbk", errors="replace")
    if ext in {".txt", ".md", ".log", ".json", ".py", ".c", ".h", ".cpp"}:
        return file_bytes.decode("utf-8", errors="replace")
    if ext in {".html", ".htm"}:
        from bs4 import BeautifulSoup
        html = file_bytes.decode("utf-8", errors="ignore")
        return BeautifulSoup(html, "html.parser").get_text(separator="\n")
    if ext == ".docx":
        return _load_docx_text(file_bytes)
    if ext == ".xlsx":
        return _load_xlsx_text(file_bytes)
    if ext == ".pptx":
        return _load_pptx_text(file_bytes)
    raise ValueError(f"不支持的文件类型: {ext}")


def load_document_chunks(file_bytes: bytes, filename: str, force_multimodal: bool = False) -> list[Chunk]:
    if force_multimodal:
        return _multimodal_chunks(file_bytes, filename)
    try:
        return load_and_split_document(file_bytes, filename)
    except ScannedPdfError:
        return _multimodal_chunks(file_bytes, filename)


def _multimodal_chunks(file_bytes: bytes, filename: str) -> list[Chunk]:
    from embkb.documents.multimodal import describe_pdf_pages
    descriptions = describe_pdf_pages(file_bytes)
    stem = Path(filename).stem
    doc_key = hashlib.sha1(filename.encode("utf-8")).hexdigest()[:8]
    chunks: list[Chunk] = []
    for i, description in enumerate(descriptions):
        text = f"【{stem} 第{i+1}页·图片识别】\n{description}"
        for chunk in _structure_aware_split(text, f"{doc_key}p{i+1}", is_markdown=True):
            body = chunk.text
            if chunk.level == 3 and "图片识别" not in body:
                body = f"【图片识别·第{i+1}页】\n" + body
            chunks.append(replace(chunk, text=body, page_start=i + 1, page_end=i + 1))
    if not chunks:
        raise ValueError(f"{filename}: 多模态解析未产出任何块")
    # 与文本链路保持一致的质量门禁
    _ensure_not_thin(chunks, filename)
    chunks, dedupe = _dedupe_chunks(chunks)
    _preflight_report(chunks, filename, dedupe)
    return chunks


class ScannedPdfError(Exception):
    pass


def _load_pdf_pages(file_bytes: bytes) -> list[str]:
    import pymupdf
    with pymupdf.open(stream=file_bytes, filetype="pdf") as document:
        if document.needs_pass:
            raise ValueError("请先解密PDF再上传")
        if not len(document):
            return []
        raw_pages, ordered_pages = [], []
        for page in document:
            blocks = [block for block in page.get_text("blocks") if block[6] == 0]
            raw_pages.append("\n".join(block[4] for block in blocks))
            ordered_pages.append("\n".join(
                block[4] for block in sorted(blocks, key=lambda block: (block[1], block[0]))
            ))
        total_chars = sum(map(len, raw_pages))
        if total_chars < len(document) * 20:
            raise ScannedPdfError(f"疑似扫描件，平均每页仅 {total_chars // len(document)} 字符")
        if _looks_like_schematic("\n\n".join(raw_pages)):
            raise ScannedPdfError("疑似原理图/图纸（文字是碎片化引脚标注）")
        return ordered_pages


def _looks_like_schematic(text: str) -> bool:
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if not lines:
        return False
    nonblank = re.sub(r"\s", "", text)
    avg_line_len = len(nonblank) / len(lines)
    digit_ratio = sum(c.isdigit() for c in nonblank) / len(nonblank)
    return avg_line_len < 10 and digit_ratio > 0.15


def _load_docx_text(file_bytes: bytes) -> str:
    import docx2txt
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name
    try:
        return docx2txt.process(tmp_path)
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def _load_xlsx_text(file_bytes: bytes) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    parts = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
            if cells:
                rows.append(" | ".join(cells))
        if rows:
            parts.append(f"[工作表: {ws.title}]\n" + "\n".join(rows))
    return "\n\n".join(parts)


def _load_pptx_text(file_bytes: bytes) -> str:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    prs = Presentation(io.BytesIO(file_bytes))
    parts = []
    for i, slide in enumerate(prs.slides, 1):
        texts = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    t = "".join(run.text for run in para.runs).strip()
                    if t:
                        texts.append(t)
            if shape.shape_type == MSO_SHAPE_TYPE.TABLE:
                for row in shape.table.rows:
                    cells = [c.text.strip() for c in row.cells]
                    if any(cells):
                        texts.append(" | ".join(cells))
        if texts:
            parts.append(f"[幻灯片 {i}]\n" + "\n".join(texts))
    return "\n\n".join(parts)