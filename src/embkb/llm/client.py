"""模型客户端、有限次重试与会话对话。"""

import asyncio
from contextlib import aclosing

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_deepseek import ChatDeepSeek
from openai import APIConnectionError, APITimeoutError, InternalServerError, RateLimitError
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_random_exponential

from embkb.config import settings
from embkb.core.memory import content_to_text, trim_history
from embkb.llm.memory import memory
from embkb.core.concurrency import model_slot
from embkb.core.telemetry import model_usage, record
from embkb.core.provider_errors import is_transient

TRANSIENT_ERRORS = (APITimeoutError, APIConnectionError, RateLimitError, InternalServerError)
CHAT_SYSTEM_PROMPT = (
    "你是「我的AI助手」，一个友好、专业的中文 AI 助手。"
    "使用简体中文，简洁准确，必要时分段。"
    "不确定或不知道时直接说明，不要编造；涉及最新信息时说明信息局限。"
)


def create_chat_model(
    temperature: float = 0.7, timeout: float = 60, *,
    disable_thinking: bool = False, max_retries: int = 0,
) -> ChatDeepSeek:
    """创建复用连接的模型，重试次数由调用方显式选择。"""
    return ChatDeepSeek(
        model=settings.deepseek_model, api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url, temperature=temperature,
        timeout=timeout, max_retries=max_retries,
        stream_usage=True,
        extra_body={"thinking": {"type": "disabled"}} if disable_thinking else None,
        http_client=httpx.Client(trust_env=False, timeout=timeout),
        http_async_client=httpx.AsyncClient(trust_env=False, timeout=timeout),
    )


chat_model = create_chat_model()
grader_model = create_chat_model(temperature=0.0, timeout=20, disable_thinking=True)


@retry(
    stop=stop_after_attempt(3), wait=wait_random_exponential(multiplier=0.5, max=4),
    retry=retry_if_exception(is_transient), reraise=True,
)
async def invoke_model(model, messages):
    """对非流式瞬时错误重试，最多三次。"""
    async with model_slot(settings.max_concurrent_model_requests,settings.model_queue_timeout_seconds):
        record("model_requests")
        result = await model.ainvoke(messages)
        raw = result.get("raw") if isinstance(result,dict) else result
        model_usage(getattr(raw,"usage_metadata",None))
        return result


async def invoke_structured(model, schema, messages):
    """保留结构化调用的原始用量，同时向业务层返回已校验对象。"""
    result = await invoke_model(model.with_structured_output(schema,include_raw=True),messages)
    if result.get("parsing_error") is not None:
        raise result["parsing_error"]
    if result.get("parsed") is None:
        raise ValueError("模型未返回有效的结构化结果")
    return result["parsed"]


async def stream_tokens(model, messages):
    """只在首个可见 token 之前重试，输出后失败不重播正文。"""
    for attempt in range(3):
        emitted = False
        last_usage = None
        try:
            async with model_slot(settings.max_concurrent_model_requests,settings.model_queue_timeout_seconds):
                record("model_requests")
                async with aclosing(model.astream(messages)) as chunks:
                    async for chunk in chunks:
                        last_usage = getattr(chunk,"usage_metadata",None) or last_usage
                        token = content_to_text(chunk.content)
                        if token:
                            emitted = True
                            yield token
            return
        except TRANSIENT_ERRORS as exc:
            if not is_transient(exc) or emitted or attempt == 2:
                raise
            await asyncio.sleep(min(0.5 * 2 ** attempt, 2))
        finally:
            model_usage(last_usage)


async def chat_with_memory(session_id: str, message: str) -> str:
    """生成完整回答后才写入会话。"""
    history = await asyncio.to_thread(memory.get_history, session_id)
    messages = [SystemMessage(content=CHAT_SYSTEM_PROMPT), *trim_history(history), HumanMessage(content=message)]
    response = await invoke_model(chat_model, messages)
    answer = content_to_text(response.content)
    await asyncio.to_thread(memory.add_pair, session_id, message, answer)
    return answer


async def stream_chat_with_memory(session_id: str, message: str):
    """流式输出回答，只保存成功完成且非空的问答。"""
    history = await asyncio.to_thread(memory.get_history, session_id)
    messages = [SystemMessage(content=CHAT_SYSTEM_PROMPT), *trim_history(history), HumanMessage(content=message)]
    parts = []
    async with aclosing(stream_tokens(chat_model, messages)) as tokens:
        async for token in tokens:
            parts.append(token)
            yield token
    answer = "".join(parts)
    if answer.strip():
        await asyncio.to_thread(memory.add_pair, session_id, message, answer)


def clear_memory(session_id: str):
    """清空指定会话的记忆。"""
    return memory.clear(session_id)
