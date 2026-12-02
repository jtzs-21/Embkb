"""rerank 服务：复用 common 的百炼重排并注入 .env 配置，产出项目层函数。"""

from embkb.core.reranker import rerank as _rerank
from embkb.config import settings


def rerank(query: str, documents: list[str]) -> list[float]:
    """用百炼 rerank 模型给 documents 逐条打分（注入项目配置）。"""
    return _rerank(
        api_key=settings.embedding_api_key,
        model=settings.rerank_model,
        query=query,
        documents=documents,
    )
