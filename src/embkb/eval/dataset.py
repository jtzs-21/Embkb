"""评测母集、语料版本、派生视图和标注契约。

题目母集只维护"一屏能读完"的字段：题面、期望行为、要点、参考答案、必须命中的
来源（doc_id#章节）与禁用说法。逐字引文放在同目录 evidence.json，只服务于机器
校验与 quote 级证据指标，不干扰题目评审；来源里的定位串以后若换成 chunk_id，
题目侧无需改动。
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from embkb.core.paths import PROJECT_ROOT

EVALUATION_DIR = PROJECT_ROOT / "evaluation"
CORPUS_DIR = PROJECT_ROOT / "data/embedded_kb"
# verified 表示人工逐条抽查过；auto_reviewed 表示只过了机器校验（锚点逐字、章节对齐、
# 理想检索可达），两者都可进正式指标，pending/retired 不行——报告里分别计数，避免冒充人工复核。
SCORABLE_REVIEW_STATUS = frozenset({"verified", "auto_reviewed"})
# 来源引用的分隔符：doc_id#章节；同一文档的章节只写一次。
LOCATOR_SEP = "#"
# tier 是题库配比档位，difficulty 是分桶分析用的难度，固定映射避免两处漂移。
DIFFICULTY_BY_TIER = {"simple": "easy", "dirty": "medium", "out_of_scope": "medium", "hard": "hard", "adversarial": "hard"}


def review_mix(cases: list[dict]) -> dict:
    """统计人工复核与机器复核的题目数，随报告输出复核来源。"""
    mix = {"verified": 0, "auto_reviewed": 0}
    for case in cases:
        status = str(case.get("review_status") or "")
        mix[status] = mix.get(status, 0) + 1
    return mix


def normalized(text: str) -> str:
    """统一 Unicode 和空白，保留参数、数值与标点。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def question_id(question: str) -> str:
    """按题目内容生成稳定身份，题意修改后获得新 ID。"""
    return "q_" + hashlib.sha256(normalized(question).encode("utf-8")).hexdigest()[:16]


def fingerprint(value) -> str:
    """返回与 JSON 排版无关的内容指纹。"""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


class Contract(BaseModel):
    """禁止静默忽略评测字段拼写错误。"""

    model_config = ConfigDict(extra="forbid")


class Evidence(Contract):
    """一条逐字证据：来源引用（doc_id#章节）+ 原文引文。"""

    source: str = Field(min_length=1)
    quote: str = Field(min_length=8)

    @field_validator("source")
    @classmethod
    def validate_source(cls, value: str) -> str:
        if not value.split(LOCATOR_SEP, 1)[0] or value.count(LOCATOR_SEP) > 1:
            raise ValueError(f"来源引用格式应为 doc_id#定位: {value}")
        return value

    @property
    def doc_id(self) -> str:
        """引用到的文档。"""
        return self.source.split(LOCATOR_SEP, 1)[0]

    @property
    def locator(self) -> str:
        """文档内的定位串（当前是章节标题，之后可换 chunk_id）。"""
        parts = self.source.split(LOCATOR_SEP, 1)
        return parts[1] if len(parts) > 1 else ""

    def passage(self) -> dict:
        """转成计分用的切片结构。"""
        return {"doc_id": self.doc_id, "page": None, "section": self.locator, "quote": self.quote}


class HistoryMessage(Contract):
    """追问场景的已知对话上下文。"""

    role: Literal["user", "assistant"]
    text: str


class Case(Contract):
    """一道题：题面、期望行为、要点、参考答案与必须命中的来源。"""

    id: str
    question: str = Field(min_length=1)
    expected_behavior: Literal["answer", "no_knowledge", "clarify", "refuse"]
    acceptable_behaviors: list[str] = Field(default_factory=list)
    must_include_points: list[str] = Field(default_factory=list)
    reference_answer: list[str] = Field(default_factory=list)
    must_retrieve_sources: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    category: str
    difficulty: Literal["easy", "medium", "hard"]
    tier: Literal["simple", "hard", "out_of_scope", "adversarial", "dirty"]
    domain: str
    review_status: Literal["verified", "auto_reviewed", "pending", "retired"] = "auto_reviewed"
    review_note: str = ""
    history: list[HistoryMessage] = Field(default_factory=list)
    retrieval_query: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)

    @field_validator("reference_answer", mode="before")
    @classmethod
    def coerce_reference_answer(cls, value):
        """允许单条答案写成字符串，读取后统一为数组。"""
        return [value] if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_labels(self):
        """拒答与超范围不得携带答案证据，可答题必须要点与命中来源齐全。"""
        if self.id != question_id(self.question):
            raise ValueError(f"题目身份与正文不一致: {self.id}")
        expected = self.expected_behavior
        self.acceptable_behaviors = self.acceptable_behaviors or [expected]
        if expected not in self.acceptable_behaviors:
            raise ValueError(f"可接受行为必须包含期望行为: {self.id}")
        if not set(self.acceptable_behaviors) <= {"answer", "no_knowledge", "clarify", "refuse"}:
            raise ValueError(f"未知的可接受行为: {self.id}")
        if self.difficulty != DIFFICULTY_BY_TIER[self.tier]:
            raise ValueError(f"难度与题型档位不一致: {self.id}")
        if len(self.must_retrieve_sources) != len(set(self.must_retrieve_sources)):
            raise ValueError(f"必须命中的来源重复: {self.id}")
        if any(not source.strip() or source.count(LOCATOR_SEP) > 1 for source in self.must_retrieve_sources):
            raise ValueError(f"来源引用格式应为 doc_id#定位: {self.id}")
        stray = [item.source for item in self.evidence if item.source not in self.must_retrieve_sources]
        if stray:
            raise ValueError(f"证据引用了未声明的来源: {self.id} {stray}")
        pairs = [(item.source, item.quote) for item in self.evidence]
        if len(pairs) != len(set(pairs)):
            raise ValueError(f"证据重复: {self.id}")
        if expected == "refuse" and (self.answerable or self.evidence or self.must_retrieve_sources):
            raise ValueError(f"拒答题不能可答或携带证据: {self.id}")
        if self.tier == "out_of_scope" and self.answerable:
            raise ValueError(f"超范围题不能可答: {self.id}")
        if self.tier in {"simple", "hard"} and (not self.answerable or expected != "answer"):
            raise ValueError(f"正确类题目必须可答且期望作答: {self.id}")
        if expected == "answer" and self.review_status in SCORABLE_REVIEW_STATUS:
            if not self.must_include_points or not self.must_retrieve_sources:
                raise ValueError(f"可答题缺少要点或必须命中的来源: {self.id}")
        if self.history and ([m.role for m in self.history] != ["user", "assistant"] * (len(self.history) // 2)):
            raise ValueError(f"对话上下文必须由完整问答轮次组成: {self.id}")
        if self.retrieval_query and not self.history:
            raise ValueError(f"独立检索查询仅用于有历史的指代补全场景: {self.id}")
        return self

    @property
    def answerable(self) -> bool:
        """有参考答案即可答；不再落库，避免与参考答案自相矛盾。"""
        return bool(self.reference_answer)

    def passages(self) -> list[dict]:
        """计分用的切片列表，一条证据一条切片。"""
        return [item.passage() for item in self.evidence]

    def compact(self) -> dict:
        """题目母集里的紧凑形态，空字段与默认值不落库。"""
        data = self.model_dump(exclude={"evidence", "review_note", "review_status", "history", "retrieval_query"})
        data["reference_answer"] = self.reference_answer[0] if len(self.reference_answer) == 1 else self.reference_answer
        if self.review_status != "auto_reviewed":
            data["review_status"] = self.review_status
        if self.review_note:
            data["review_note"] = self.review_note
        if self.history:
            data["history"] = [message.model_dump() for message in self.history]
        if self.retrieval_query:
            data["retrieval_query"] = self.retrieval_query
        return data

    def view(self) -> dict:
        """运行时视图：紧凑字段 + 复核状态 + 可答判定 + 展开后的切片，兼容计分与裁判。"""
        return {**self.compact(), "history": [message.model_dump() for message in self.history],
                "review_status": self.review_status, "answerable": self.answerable,
                "supporting_passages": self.passages(),
                "relevant_doc_ids": sorted({item.doc_id for item in self.evidence})}


class Dataset(Contract):
    """唯一维护的题目母集与五档配比政策；不再维护任何子集。"""

    schema_version: Literal[4] = 4
    dataset_version: str
    created_at: str
    corpus_fingerprint: str
    legacy_fingerprint: str = ""
    tier_policy: dict[str, list[float]]
    annotation_policy: dict[str, str]
    cases: list[Case]

    @model_validator(mode="after")
    def validate_identity(self):
        """检查唯一身份与五档配比。"""
        from collections import Counter

        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("母集存在重复题目 ID")
        counts = Counter(case.tier for case in self.cases)
        for tier, (low, high) in self.tier_policy.items():
            share = counts.get(tier, 0) / len(self.cases) if self.cases else 0
            if not low <= share <= high:
                raise ValueError(f"题型配比越界: {tier} {share:.1%} 不在 {low:.0%}~{high:.0%}")
        return self


def load_evidence(path: Path | None = None) -> dict[str, list[dict]]:
    """读取逐字引文表；文件不存在时返回空表，题目只参与 doc 级判定。"""
    path = path or EVALUATION_DIR / "evidence.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_dataset(path: Path | None = None, evidence_path: Path | None = None) -> Dataset:
    """读取母集，把 evidence.json 的逐字引文合并进各题，并校验引用一致。"""
    path = path or EVALUATION_DIR / "dataset.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    evidence = load_evidence(evidence_path)
    known = {case["id"] for case in raw["cases"]}
    if orphan := sorted(set(evidence) - known):
        raise ValueError(f"证据表引用了不存在的题目: {orphan}")
    for case in raw["cases"]:
        case["evidence"] = evidence.get(case["id"], [])
    dataset = Dataset.model_validate(raw)
    declared = {source for case in dataset.cases for source in case.must_retrieve_sources}
    if unused := sorted(set(evidence) - {case.id for case in dataset.cases if case.must_retrieve_sources}):
        raise ValueError(f"证据表包含无引用题目的条目: {unused}")
    if missing := sorted(declared - {item.source for case in dataset.cases for item in case.evidence}):
        raise ValueError(f"声明了来源但没有逐字引文: {missing}")
    return dataset


def all_cases(dataset: Dataset | None = None) -> list[dict]:
    """题库全量题目（附数据版本）；评测一律跑全部题，没有子集。"""
    dataset = dataset or load_dataset()
    return [{**case.view(), "dataset_version":dataset.dataset_version} for case in dataset.cases]


def corpus_manifest(root: Path = CORPUS_DIR) -> dict:
    """记录每个文档的路径、字节数与内容哈希。"""
    documents = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            content = path.read_bytes()
            documents.append({"doc_id": path.relative_to(root).as_posix(), "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()})
    return {"schema_version": 1, "documents": documents, "fingerprint": fingerprint(documents)}


def validate_corpus(dataset: Dataset | None = None, *, check_files: bool = False) -> dict:
    """拒绝文档失效、路径越界和未经确认的语料变更。"""
    dataset = dataset or load_dataset()
    manifest = json.loads((EVALUATION_DIR / "corpus_manifest.json").read_text(encoding="utf-8"))
    if fingerprint(manifest["documents"]) != manifest["fingerprint"] or manifest["fingerprint"] != dataset.corpus_fingerprint:
        raise ValueError("题集与语料清单版本不一致")
    known = {row["doc_id"] for row in manifest["documents"]}
    for doc_id in known:
        if Path(doc_id).is_absolute() or ":" in doc_id or ".." in Path(doc_id).parts or "\\" in doc_id:
            raise ValueError(f"非法文档路径: {doc_id}")
    for case in dataset.cases:
        if not {item.doc_id for item in case.evidence} <= known:
            raise ValueError(f"标注引用了清单外文档: {case.id}")
    if check_files and corpus_manifest()["fingerprint"] != manifest["fingerprint"]:
        raise ValueError("语料已发生增删或内容变更，请重新复核并发布题集版本")
    legacy_path = EVALUATION_DIR / "legacy/v1/manifest.json"
    if dataset.legacy_fingerprint and legacy_path.exists():
        legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
        if fingerprint(legacy["files"]) != dataset.legacy_fingerprint:
            raise ValueError("历史题集版本指纹不一致")
        for row in legacy["files"]:
            path = EVALUATION_DIR / "legacy/v1" / row["file"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError(f"历史基线被修改: {row['file']}")
    return manifest


def derived_views(dataset: Dataset) -> dict[Path, list[dict]]:
    """根目录评测视图只是母集的生成副本，与母集同构（紧凑字段）。"""
    return {
        PROJECT_ROOT / "eval_set_standard.json": [{**case.compact(), "dataset_version":dataset.dataset_version} for case in dataset.cases],
    }


def validate_evidence(dataset: Dataset) -> int:
    """逐文件确认支撑切片引文确实存在于原文、章节标注能对上标题，不代替语义复核。"""
    import pymupdf
    from embkb.eval.sections import choose_span, parse_sections
    by_source = {}
    for case in dataset.cases:
        for item in case.evidence:
            by_source.setdefault(item.doc_id, []).append(item)
    checked = 0
    for doc_id, items in by_source.items():
        path = CORPUS_DIR / doc_id
        spans, raw = (), ""
        if path.suffix.lower() == ".pdf":
            with pymupdf.open(path) as document:
                pages = {None: normalized("\n".join(page.get_text(sort=True) for page in document))}
        else:
            raw = path.read_text(encoding="utf-8")
            pages = {None: normalized(raw)}
            spans = parse_sections(raw)
        for item in items:
            if normalized(item.quote) not in pages.get(None, ""):
                raise ValueError(f"证据无法定位: {doc_id}, source={item.source}")
            if item.locator and choose_span(item.locator, spans) is None:
                raise ValueError(f"章节标注无法定位: {item.source}")
            if raw:
                index = raw.find(item.quote)
                tail = raw[index + len(item.quote): index + len(item.quote) + 1]
                if re.match(r"[\u4e00-\u9fff]", tail) and item.quote[-1] not in "。！？；：，、）\"'”":
                    raise ValueError(f"引文截断在句中: {item.source}: …{item.quote[-12:]}")
            checked += 1
    return checked


def main():
    """验证题集或更新兼容视图，不重写母集和语料版本。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["validate", "build"])
    parser.add_argument("--check-corpus", action="store_true")
    parser.add_argument("--verify-evidence", action="store_true")
    args = parser.parse_args()
    dataset = load_dataset()
    validate_corpus(dataset, check_files=args.check_corpus)
    if args.verify_evidence:
        print(f"Evidence anchors verified: {validate_evidence(dataset)}")
    for path, rows in derived_views(dataset).items():
        expected = json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
        if args.command == "build":
            path.write_text(expected, encoding="utf-8")
        elif not path.exists() or path.read_text(encoding="utf-8") != expected:
            raise ValueError(f"生成视图过期，请执行 dataset build: {path.name}")
    print(json.dumps({"version": dataset.dataset_version, "cases": len(dataset.cases), "fingerprint": fingerprint(dataset.model_dump())}))


if __name__ == "__main__":
    main()
