"""embedding 服务：复用 common 的 AliyunEmbeddings 并注入 .env 配置，产出项目级单例。"""

from embkb.core.embedding import AliyunEmbeddings
from embkb.config import settings

embedding_model = AliyunEmbeddings(
    api_key=settings.embedding_api_key,
    base_url=settings.embedding_base_url,
    model=settings.embedding_model,
)
