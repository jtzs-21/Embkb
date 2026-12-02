"""百炼 Rerank 重排（api_key/model 依赖注入，不依赖项目配置），返回与 documents 顺序一致的分数列表。"""

from dashscope import TextReRank
from embkb.core.telemetry import record
from embkb.core.caching import SingleFlight
from functools import lru_cache
import math
from tenacity import (
    retry,
    stop_after_attempt,
    wait_random_exponential,
)

# 网络类瞬时错误（连接被断、超时、DNS 抖动），链路会成片抖动故必须重试。
_TRANSIENT = (ConnectionError, TimeoutError, OSError)


class RerankAPIError(RuntimeError):
    """重排接口返回了非 200。带上状态码和原始 code/message，别只报一句"失败了"。"""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(f"重排接口返回 {status_code} code={code} message={message}")
        self.status_code = status_code
        self.code = code
        self.message = message


def _is_retryable_api_error(exc: Exception) -> bool:
    """接口级的瞬时错误：服务端 5xx、限流 429。参数错、鉴权错不重试。"""
    return isinstance(exc, RerankAPIError) and (
        exc.status_code >= 500 or exc.status_code == 429
    ) and exc.code.lower() != "insufficient_quota"


@retry(
    stop=stop_after_attempt(4),
    wait=wait_random_exponential(multiplier=0.5, max=8),
    retry=lambda state: isinstance(state.outcome.exception(), _TRANSIENT)
    or _is_retryable_api_error(state.outcome.exception()),
    reraise=True,  # 重试用尽后抛原始异常，不包一层 tenacity 的壳
)
def _call(api_key: str, model: str, query: str, documents: list[str]):
    record("rerank_requests")
    record("rerank_characters",len(query)+sum(map(len,documents)))
    resp = TextReRank.call(
        api_key=api_key,
        model=model,
        query=query,
        documents=documents,
        request_timeout=20,
    )
    # 必须先看 status_code 再碰 output：出错时 resp.output 是 None，取 .results 会抛与真实原因无关的 AttributeError。
    if resp.status_code != 200:
        raise RerankAPIError(
            resp.status_code,
            str(getattr(resp, "code", "")),
            str(getattr(resp, "message", "")),
        )
    return resp


_flight = SingleFlight()


def rerank(api_key: str, model: str, query: str, documents: list[str]) -> list[float]:
    record("rerank_queries")
    key = (api_key,model,query,tuple(documents))
    return list(_flight.run(key,lambda:_cached_rerank(*key),lambda:record("rerank_coalesced_queries")))


@lru_cache(maxsize=128)
def _cached_rerank(api_key: str, model: str, query: str, documents: tuple[str,...]) -> tuple[float,...]:
    """调用百炼 rerank 模型给 documents 逐条打分，返回与 documents 顺序一致的分数列表。"""
    resp = _call(api_key, model, query, list(documents))

    scores = [0.0] * len(documents)
    returned = set()
    for item in resp.output.results:
        index,score = item["index"],item["relevance_score"]
        if not isinstance(index,int) or index<0 or index>=len(documents) or index in returned or not math.isfinite(score):
            raise RuntimeError("重排返回了重复索引、越界索引或无效分数")
        scores[index] = score
        returned.add(index)
    # 返回条数对不上说明响应残缺，剩下的 0.0 是"没打上分"而非"不相关"，宁可显式失败。
    if len(returned) != len(documents):
        raise RuntimeError(
            f"重排返回条数不符：请求 {len(documents)} 条，实得 {len(returned)} 条"
        )
    return tuple(scores)
