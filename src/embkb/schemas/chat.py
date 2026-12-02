from pydantic import BaseModel, Field, JsonValue

# 会话 ID 同时用于 Redis 键与 URL 路径。
SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class ChatRequest(BaseModel):
    """对话请求：前端发送的消息。"""

    message: str = Field(..., description="用户消息", min_length=1)
    session_id: str = Field(
        ...,
        description="会话ID：同一个 ID 共享同一份记忆",
        pattern=SESSION_ID_PATTERN,
    )


class ChatResponse(BaseModel):
    """对话响应：后端返回的消息。"""

    content: str = Field(..., description="AI 回复内容")


class SessionInfo(BaseModel):
    """历史列表里的一条会话。"""

    session_id: str
    title: str = Field(..., description="标题取最近一轮的提问（见 core/memory.py 的说明）")
    updated_at: float | None = Field(
        None,
        description="最后一次说话的 Unix 时间戳；后端拿不到时是 null，前端不显示",
    )
    message_count: int
    kind: str = Field(..., description="会话 ID 的前缀：kb / chat / agent …")


class SessionListResponse(BaseModel):
    """历史列表；`backend` 要一起返回——联网那份历史存在 Redis 里、进程内那份重启就没，前端得据此告诉用户"这份历史会不会自己消失"。"""

    sessions: list[SessionInfo]
    total: int
    backend: str


class SessionMessage(BaseModel):
    """历史消息；新知识库回答可附带当轮证据快照。"""

    role: str = Field(..., description="user 或 assistant")
    text: str
    replay: dict[str, JsonValue] | None = None


class SessionDetailResponse(BaseModel):
    """某条会话的完整消息列表。"""

    session_id: str
    title: str
    messages: list[SessionMessage]
