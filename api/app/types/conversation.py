"""会话相关的请求 / 响应模型。"""
from datetime import datetime

from pydantic import BaseModel, Field


class ConversationCreate(BaseModel):
    """创建会话请求体（title 可空，由服务端按首条消息自动生成）。"""

    title: str | None = Field(default=None, max_length=255, description="会话标题")


class ConversationResponse(BaseModel):
    """会话响应体。"""

    id: int
    title: str
    created_at: datetime
    updated_at: datetime