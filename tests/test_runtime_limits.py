"""验证容量、同会话顺序、取消清理及真实用量透传。"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading
import time
from types import SimpleNamespace

from langchain_core.messages import AIMessage
import pytest

from embkb.core.concurrency import QueueBusyError, _state, request_slot
from embkb.core.embedding import AliyunEmbeddings
from embkb.core.telemetry import Usage, usage_scope
from embkb.llm.client import invoke_structured


def test_session_waiters_do_not_occupy_global_slots_and_cancellation_cleans_up():
    async def run():
        entered, release = asyncio.Event(),asyncio.Event()
        async def first():
            async with request_slot("same",2,1):
                entered.set()
                await release.wait()
        active = asyncio.create_task(first())
        await entered.wait()
        async def duplicate():
            async with request_slot("same",2,1):
                raise AssertionError("同会话不得并行进入")
        queued = asyncio.create_task(duplicate())
        await asyncio.sleep(0)
        async with request_slot("other",2,0.1):
            assert not queued.done()
        queued.cancel()
        with pytest.raises(asyncio.CancelledError): await queued
        release.set()
        await active
        assert not _state()["sessions"]
    asyncio.run(run())


def test_queue_timeout_does_not_leak_capacity():
    async def run():
        async with request_slot(None,1,1):
            with pytest.raises(QueueBusyError):
                async with request_slot("waiting",1,0.01): pass
        async with request_slot("waiting",1,0.1): pass
        assert not _state()["sessions"]
    asyncio.run(run())


def test_concurrent_identical_embeddings_share_one_provider_request(monkeypatch):
    model = AliyunEmbeddings("test","https://example.invalid/v1","model")
    calls = []
    gate = threading.Barrier(8)
    def embed(_):
        calls.append(True)
        time.sleep(0.04)
        return [[0.1,0.2]]
    def query():
        gate.wait()
        return model.embed_query("identical")
    monkeypatch.setattr(model,"_embed",embed)
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            vectors = list(executor.map(lambda _:query(),range(8)))
        assert len(calls) == 1
        vectors[0][0] = 9
        assert vectors[1] == [0.1,0.2]
    finally:
        model.client.close()
        model._query_vector.cache_clear()


def test_structured_usage_is_measured_without_an_extra_model_call():
    calls = []
    class Model:
        def with_structured_output(self,schema,include_raw):
            assert include_raw
            return self
        async def ainvoke(self,messages):
            calls.append(True)
            return {"parsed":"parsed","parsing_error":None,"raw":AIMessage(content="",usage_metadata={"input_tokens":12,"output_tokens":3,"total_tokens":15})}
    usage = Usage()
    with usage_scope(usage):
        assert asyncio.run(invoke_structured(Model(),object,[])) == "parsed"
    values = usage.snapshot()
    assert len(calls) == values["model_requests"] == 1
    assert values["model_input_tokens"] == 12
    assert values["model_output_tokens"] == 3
    assert values["model_usage_complete"]


def test_quota_exhaustion_is_not_retried_as_throttling():
    import httpx
    from openai import RateLimitError
    from embkb.core.provider_errors import is_transient
    response = httpx.Response(429,request=httpx.Request("POST","https://example.invalid"))
    assert not is_transient(RateLimitError("quota",response=response,body={"code":"insufficient_quota"}))
    assert is_transient(RateLimitError("throttle",response=response,body={"code":"rate_limit_exceeded"}))
