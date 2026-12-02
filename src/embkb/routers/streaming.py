"""SSE 编码、结果映射与生成器清理。"""

import json
import asyncio
import logging
from contextlib import aclosing

from fastapi.responses import StreamingResponse

from embkb.schemas.rag import citations_from_hits
from embkb.config import settings
from embkb.core.concurrency import QueueBusyError
from openai import RateLimitError, PermissionDeniedError, APIStatusError

logger = logging.getLogger(__name__)


def answer_result(result: dict) -> dict:
    """把内部命中结果映射为统一的公开回答载荷。"""
    hits = result.get("hits") or []
    return {
        "answer": result.get("answer", ""), "sources": [h["source"] for h in hits],
        "citations": [c.model_dump() for c in citations_from_hits(hits)],
        "trace": result.get("trace") or {}, "verdict": result.get("verdict", "answer"),
    }


def event_response(events, error_message: str, *, map_answer: bool = False):
    """编码事件并在断线或结束时关闭完整业务生成器。"""
    async def generate():
        try:
            async with asyncio.timeout(settings.rag_timeout_seconds), aclosing(events):
                async for event in events:
                    if map_answer and "result" in event:
                        event = {"result": answer_result(event["result"])}
                    yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        except QueueBusyError as exc:
            yield "data: " + json.dumps({"error":str(exc),"code":"busy"},ensure_ascii=False) + "\n\n"
        except RateLimitError:
            yield "data: " + json.dumps({"error":"模型服务暂时限流，请稍后重试。","code":"upstream_rate_limit"},ensure_ascii=False) + "\n\n"
        except PermissionDeniedError:
            yield "data: " + json.dumps({"error":"模型服务当前不可用，请检查服务配置。","code":"upstream_permission"},ensure_ascii=False) + "\n\n"
        except APIStatusError:
            yield "data: " + json.dumps({"error":"模型服务当前不可用，请稍后再试。","code":"upstream_unavailable"},ensure_ascii=False) + "\n\n"
        except Exception:
            logger.exception(error_message)
            yield "data: " + json.dumps({"error": error_message}, ensure_ascii=False) + "\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
