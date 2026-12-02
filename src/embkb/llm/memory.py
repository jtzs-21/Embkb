"""memory 服务接线：优先 Redis，连不上回落进程内记忆（core/memory.py 提供两个通用实现，这里选型）。"""

import logging

from embkb.config import settings
from embkb.core.memory import RedisSessionMemory, SessionMemory

logger = logging.getLogger(__name__)


def _build():
    """选一个会话记忆后端，返回 (实例, 后端名)。Redis 不可用时回落进程内记忆并打 WARNING。"""
    if settings.session_memory_backend == "memory":
        return SessionMemory(), "memory"
    try:
        import redis

        client = redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=2,  # 正常调用留宽一点，慢网络不至于误判
        )
        client.ping()
        memory = RedisSessionMemory(
            client,
            prefix=settings.redis_session_prefix,
            ttl_seconds=settings.redis_session_ttl_days * 24 * 3600,
        )
        logger.info(
            "会话记忆后端：Redis（%s，前缀 %s，TTL %d 天）",
            settings.redis_url,
            settings.redis_session_prefix,
            settings.redis_session_ttl_days,
        )
        return memory, "redis"
    except Exception as exc:
        logger.warning(
            "Redis 会话记忆不可用（%s: %s），已回落到进程内记忆——"
            "服务重启后历史会丢失。",
            type(exc).__name__,
            exc,
        )
        return SessionMemory(), "memory"


memory, memory_backend = _build()


def record_turn(session_id: str, question: str, answer: str, *, replay: dict | None = None) -> None:
    """把一轮问答写进历史（三条路统一入口）；空回答不写。"""
    if not (answer or "").strip():
        return
    memory.add_pair(session_id, question, answer, replay=replay)
