"""按事件循环管理并发容量，并串行化同一会话，取消时释放所有占用。"""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import time


class QueueBusyError(RuntimeError):
    pass


@dataclass
class _Session:
    lock: asyncio.Lock
    users: int = 0


def _state():
    loop = asyncio.get_running_loop()
    state = getattr(loop,"_embkb_limits",None)
    if state is None:
        state = {"pools":{},"sessions":{}}
        setattr(loop,"_embkb_limits",state)
    return state


@asynccontextmanager
async def request_slot(session_id: str | None, limit: int, timeout: float):
    state = _state()
    pool = state["pools"].setdefault(("request",limit),asyncio.Semaphore(limit))
    entry = None
    if session_id:
        entry = state["sessions"].setdefault(session_id,_Session(asyncio.Lock()))
        entry.users += 1
    held_session = held_pool = False
    started = time.perf_counter()
    try:
        try:
            async with asyncio.timeout(timeout):
                # 同会话等待不占用全局名额，其他会话可以并行继续。
                if entry:
                    await entry.lock.acquire()
                    held_session = True
                await pool.acquire()
                held_pool = True
        except TimeoutError as exc:
            raise QueueBusyError("当前请求较多，请稍后重试。") from exc
        yield round((time.perf_counter()-started)*1000)
    finally:
        if held_pool: pool.release()
        if held_session: entry.lock.release()
        if entry:
            entry.users -= 1
            if not entry.users: state["sessions"].pop(session_id,None)


@asynccontextmanager
async def model_slot(limit: int, timeout: float):
    pool = _state()["pools"].setdefault(("model",limit),asyncio.Semaphore(limit))
    try:
        async with asyncio.timeout(timeout):
            await pool.acquire()
    except TimeoutError as exc:
        raise QueueBusyError("模型服务繁忙，请稍后重试。") from exc
    try:
        yield
    finally:
        pool.release()
