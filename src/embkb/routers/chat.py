import asyncio
from contextlib import aclosing
from fastapi import APIRouter, HTTPException
from langchain_core.messages import HumanMessage

from embkb.core.memory import content_to_text, title_of
from embkb.schemas.chat import (
    ChatRequest,
    ChatResponse,
    SessionDetailResponse,
    SessionInfo,
    SessionListResponse,
    SessionMessage,
)
from embkb.llm.dify_client import stream_dify
from embkb.llm.client import chat_with_memory, clear_memory, stream_chat_with_memory
from embkb.llm.memory import memory, memory_backend, record_turn
from embkb.routers.streaming import event_response

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/stream")
async def chat_stream(data: ChatRequest):
    """流式对话：SSE 实时推送，带会话记忆。"""

    async def events():
        async with aclosing(stream_chat_with_memory(data.session_id, data.message)) as tokens:
            async for token in tokens:
                yield {"content": token}
    return event_response(events(), "DeepSeek 请求失败")


@router.post("/invoke", response_model=ChatResponse)
async def chat_invoke(data: ChatRequest):
    """非流式对话：一次性返回完整响应，带会话记忆。"""
    response = await chat_with_memory(data.session_id, data.message)

    return ChatResponse(content=response)


@router.post("/dify")
async def chat_dify(data: ChatRequest):
    """调 Dify 主管问答（多智能体），流式返回（SSE 打字机）：帧的形状和另外两条路一致（`content` 增量 + `step` 步骤），编排在 `stream_dify`，路由只转发；这条路的引用是空的（Dify 不返回引用明细，界面上要讲清楚不是"没检索"）。"""

    async def events():
        parts = []
        async with aclosing(stream_dify(data.message, data.session_id)) as stream:
            async for event in stream:
                if "content" in event:
                    parts.append(event["content"])
                yield event
        await asyncio.to_thread(record_turn, data.session_id, data.message, "".join(parts))
    return event_response(events(), "Dify 调用失败，请确认 Dify 服务可用，或切回本地 Agent。")


@router.delete("/memory/{session_id}")
def clear_session_memory(session_id: str):
    """清空指定会话的记忆。"""
    success = clear_memory(session_id)
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"message": "会话记忆已清空"}


@router.get("/sessions", response_model=SessionListResponse)
def list_sessions():
    """列出所有历史会话，**最近说话的在前**（顺序由存储层的剩余 TTL 降序决定，这里不再重排）。"""
    rows = memory.list_sessions()
    return SessionListResponse(
        sessions=[SessionInfo(**{k: v for k, v in r.items() if k != "_ttl"}) for r in rows],
        total=len(rows),
        backend=memory_backend,
    )


@router.get("/sessions/{session_id}", response_model=SessionDetailResponse, response_model_exclude_none=True)
def get_session(session_id: str):
    """读取历史消息及随知识库回答保存的证据快照。"""
    history = memory.get_history(session_id)
    if not history:
        raise HTTPException(status_code=404, detail="会话不存在或已过期")
    messages = [
        SessionMessage(
            role="user" if isinstance(m, HumanMessage) else "assistant",
            text=content_to_text(m.content),
            replay=m.additional_kwargs.get("rag_replay") if not isinstance(m, HumanMessage) else None,
        )
        for m in history
    ]
    return SessionDetailResponse(
        session_id=session_id,
        title=title_of(history) or session_id,
        messages=messages,
    )
