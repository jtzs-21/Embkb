"""Agent 流式问答接口。"""

from fastapi import APIRouter

from embkb.agents.agent import run_agent_events
from embkb.routers.streaming import event_response
from embkb.schemas.agent import AgentRequest

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("/chat")
async def agent_chat(data: AgentRequest):
    """转发工具步骤、答案和引用。"""
    return event_response(run_agent_events(data.message, data.session_id), "Agent 请求失败", map_answer=True)
