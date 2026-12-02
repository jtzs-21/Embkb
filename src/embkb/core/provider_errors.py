"""区分快速重试、需要平滑调度的token限流和持久配额错误。"""

from openai import APIConnectionError, APITimeoutError, InternalServerError, RateLimitError

TRANSIENT_ERRORS = (APITimeoutError,APIConnectionError,RateLimitError,InternalServerError)


def is_allocation_throttle(exc: BaseException) -> bool:
    """百炼的AllocationQuota是TPS/TPM限制，需平滑调度而非快速重试。"""
    return isinstance(exc,RateLimitError) and "allocated quota exceeded" in str(exc).lower()


def is_transient(exc: BaseException) -> bool:
    if not isinstance(exc,TRANSIENT_ERRORS): return False
    body = getattr(exc,"body",{})
    code = getattr(exc,"code",None)
    if isinstance(body,dict):
        details = body.get("error",body)
        if isinstance(details,dict): code = details.get("code") or code
    return str(code).lower() != "insufficient_quota"
