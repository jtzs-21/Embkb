from pydantic import BaseModel, Field


class KbSearchRequest(BaseModel):
    """知识库检索请求（供 Dify 等外部平台调用的工具接口）。"""

    query: str = Field(..., description="用户问题", min_length=1)
    top_k: int = Field(5, ge=1, le=20, description="返回的片段数")


class KbSearchHit(BaseModel):
    """单条检索命中。"""

    text: str
    source: str
    # 向量相似度（COSINE，越大越相似）；只被关键词命中的片段没有向量分，为 null
    score: float | None = None
    rerank_score: float | None = None  # 重排后分数（混合检索总有）


class KbSearchResponse(BaseModel):
    """知识库检索响应：命中的片段列表。"""

    hits: list[KbSearchHit]
