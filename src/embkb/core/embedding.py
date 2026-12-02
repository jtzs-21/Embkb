"""阿里云百炼 Embedding（可复用）：api_key/base_url/model 走构造参数依赖注入，不在内部 import 任何项目配置。"""

import httpx
from functools import lru_cache
from embkb.core.telemetry import record
from embkb.core.caching import SingleFlight
from langchain_core.embeddings import Embeddings
from openai import APIConnectionError, APITimeoutError, InternalServerError, OpenAI, RateLimitError
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)
from embkb.core.provider_errors import is_transient

# 只对瞬时错误（超时、连接中断、限流）重试，参数写错这类逻辑错误不重试。
TRANSIENT_ERRORS = (APITimeoutError, APIConnectionError, RateLimitError, InternalServerError)


class AliyunEmbeddings(Embeddings):
    """阿里云百炼 Embedding 实现（OpenAI 兼容模式）：实现 langchain Embeddings 的 embed_documents/embed_query 两个方法。"""

    def __init__(self, api_key: str, base_url: str, model: str, batch_size: int = 10):
        if batch_size < 1:
            raise ValueError("batch_size 必须为正整数")
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=20, max_retries=0,
            http_client=httpx.Client(trust_env=False, timeout=20),
        )
        self.model = model
        self.batch_size = batch_size
        self._query_flight = SingleFlight()

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_random_exponential(multiplier=0.5, max=4),
        retry=retry_if_exception(is_transient),
        reraise=True,  # 重试用尽后抛原始异常，而不是 tenacity 的包装异常
    )
    def _embed(self, texts: list[str]) -> list[list[float]]:
        """一次 API 调用，返回对应的向量列表。"""
        record("embedding_requests")
        record("embedding_characters",sum(map(len,texts)))
        result = self.client.embeddings.create(model=self.model, input=texts)
        if result.usage is not None:
            record("embedding_tokens",result.usage.total_tokens)
        return [item.embedding for item in result.data]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """批量向量化。分批调用，避免一次传太多文本超限。"""
        all_embeddings = []
        for i in range(0, len(texts), self.batch_size):
            all_embeddings.extend(self._embed(texts[i:i + self.batch_size]))
        return all_embeddings

    def embed_query(self, text: str) -> list[float]:
        """单个查询向量化。"""
        record("embedding_queries")
        key = (self.model,str(self.client.base_url),text)
        return list(self._query_flight.run(key,lambda:self._query_vector(*key),lambda:record("embedding_coalesced_queries")))

    @lru_cache(maxsize=512)
    def _query_vector(self, model: str, base_url: str, text: str) -> tuple[float, ...]:
        """按模型、服务地址和完整查询缓存向量，返回不可变值。"""
        return tuple(self._embed([text])[0])
