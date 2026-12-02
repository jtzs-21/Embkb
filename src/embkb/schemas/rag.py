from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from embkb.schemas.chat import SESSION_ID_PATTERN


class UploadResponse(BaseModel):
    """上传受理结果：上传改为异步后返回的是**受理**而不是**完成**（`chunk_count` 此刻还不知道、完成前恒为 0，拿 `job_id` 去查）；`status` 取值：pending / done / failed。"""

    filename: str
    chunk_count: int = 0  # 异步受理时未知，完成前恒为 0
    duplicated: bool = False  # True 表示该文档已存在，本次未重复入库
    job_id: int | None = None  # 拿它去查 /api/rag/upload/jobs/{job_id}
    status: str = "pending"


class IndexJobInfo(BaseModel):
    """一条索引任务的状态。"""

    id: int
    filename: str
    status: str  # pending / running / done / failed
    chunk_count: int = 0
    error: str = ""  # 失败原因（只在 failed 时有内容）
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class IndexJobListResponse(BaseModel):
    """最近的任务列表（页面刷新后据此恢复上传进度）。"""

    jobs: list[IndexJobInfo]
    total: int


class DocumentInfo(BaseModel):
    """单条已上传文档的元数据（对应 document_store 里的一条记录）。"""

    id: int
    filename: str
    chunk_count: int
    created_at: datetime  # 上传时间，Pydantic 会自动把字符串/时间转成 datetime


class DocumentListResponse(BaseModel):
    """文档列表响应：一个文档数组 + 总数。"""

    documents: list[DocumentInfo]
    total: int  # 文档总数（= len(documents)，冗余字段，方便前端直接取，不用自己数）


class AskRequest(BaseModel):
    """RAG 问答请求。"""

    question: str = Field(..., description="用户问题", min_length=1)
    scope: Literal["stm32f103c8t6-can"] | None = None
    top_k: int = Field(5, ge=1, le=10, description="检索返回的片段数")
    allow_web: bool = Field(True,description="本地资料不足时是否允许联网补充；关闭后仅使用知识库")
    use_transform: bool = Field(False, description="是否启用 Query 转换（往具体走，提炼术语）")
    use_hyde: bool = Field(False, description="是否启用 HyDE 假设文档嵌入（按需开启）")
    use_stepback: bool = Field(
        False,
        description="是否启用 Step-back（抽象出上位问题，与原问题拼接后检索）",
    )
    session_id: str | None = Field(
        None,
        description=(
            "会话ID。给了就把这一轮记进历史、并把上文当上下文一起生成；"
            "不给则是一问一答，**行为和加这个字段之前完全一样**"
            "（`eval/faithfulness.py` 走的就是不给的这条路）"
        ),
        pattern=SESSION_ID_PATTERN,
    )


class Citation(BaseModel):
    """单条引用：这个回答的依据之一——哪个文档的哪段、相关度多少，让用户能点开看是哪段资料支撑了答案；snippet 是列表预览（截到 240 字），text 是完整原文供"展开全文"用。"""

    citation_id: int | None = None
    source: str  # 来源文档文件名
    page_start: int | None = None
    page_end: int | None = None
    source_url: str | None = None
    source_revision: str | None = None
    source_section: str | None = None
    snippet: str  # 预览：截断后用于列表展示
    text: str = ""  # 完整片段原文
    # 重排降级时分数为 None。
    score: float | None = None
    merged: bool = False
    merged_child_count: int = 0
    text_length: int = 0


class AskResponse(BaseModel):
    """RAG 问答响应。"""

    answer: str
    sources: list[str]  # 回答依据的文档来源（文件名列表，保留兼容旧调用）
    citations: list[Citation] = []  # 更细的引用：来源 + 片段 + 分数（默认空列表兼容）
    # verdict 表示问答结果，route 表示管线路由。
    verdict: str = Field(default="answer", description="answer=生成回答，no_knowledge=缺少证据，clarify=请求补充关键条件")
    trace: dict | None = None


class DebugHit(BaseModel):
    """调试端点：单条检索命中。"""

    text: str
    source: str
    # 仅由 BM25 召回的片段没有向量分。
    score: float | None = None
    rerank_score: float | None = None  # 重排后分数（reranking 打开时才有）
    merged: bool = False
    merged_child_count: int = 0
    text_length: int = 0


class DebugResponse(BaseModel):
    """调试端点响应：问题 + 检索到的片段和分数 + 这一趟检索的过程读数。"""

    question: str
    hits: list[DebugHit]
    trace: dict | None = None


class CountResponse(BaseModel):
    """返回当前向量库中已存储的文本块数量。"""

    chunk_count: int


class SmartAskResponse(BaseModel):
    """智能路由问答响应：回答 + 走了哪条路。"""

    answer: str
    route: str  # "simple"（传统RAG）或 "complex"（Agentic RAG）
    citations: list[Citation] = []
    verdict: str = "answer"
    trace: dict | None = None


SNIPPET_CHARS = 240


def citations_from_hits(hits: list[dict]) -> list[Citation]:
    """检索结果 → 引用列表。"""
    return [
        Citation(
            citation_id=h.get("citation_id"),
            source=h["source"],
            page_start=h.get("page_start") or None,
            page_end=h.get("page_end") or None,
            source_url=h.get("source_url"),
            source_revision=h.get("source_revision"),
            source_section=h.get("source_section"),
            snippet=h["text"][:SNIPPET_CHARS],
            text=h["text"],
            score=h.get("rerank_score"),
            merged=h.get("merged", False),
            merged_child_count=h.get("merged_child_count", 0),
            text_length=len(h["text"]),
        )
        for h in hits
    ]
