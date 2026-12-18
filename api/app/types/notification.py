"""站内通知相关的枚举与响应模型。"""
import enum
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class NotificationType(str, enum.Enum):
    """通知类型：组织邀请 / 系统公告（预留）。"""

    ORG_INVITE = "org_invite"
    SYSTEM_ANNOUNCEMENT = "system_announcement"


class NotificationResponse(BaseModel):
    """单条通知响应。"""

    id: int
    type: NotificationType
    title: str
    content: str
    payload: dict[str, Any] | None = None
    is_read: bool
    read_at: datetime | None = None
    # 仅 org_invite 类型返回：关联邀请的当前状态，便于前端禁用失效按钮
    invite_status: str | None = None
    created_at: datetime


class UnreadCountResponse(BaseModel):
    """未读通知数量响应。"""

    count: int
