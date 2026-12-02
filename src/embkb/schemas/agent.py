from pydantic import BaseModel, Field


class AgentRequest(BaseModel):
    """Agent 对话请求。"""

    message: str = Field(..., description="用户消息", min_length=1)
    session_id: str = Field(..., description="会话ID：同一个 ID 共享同一段 Agent 记忆")
