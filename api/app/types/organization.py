"""组织、成员与邀请相关的请求 / 响应模型与枚举。"""
import enum
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class OrganizationRole(str, enum.Enum):
    """组织成员角色。"""

    OWNER = "owner"
    MEMBER = "member"


class InviteStatus(str, enum.Enum):
    """组织邀请状态。"""

    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    REVOKED = "revoked"
    EXPIRED = "expired"


class OrganizationCreate(BaseModel):
    """创建组织请求体。"""

    name: str = Field(..., min_length=1, max_length=100, description="组织名称")


class OrganizationUpdate(BaseModel):
    """更新组织请求体。"""

    name: str | None = Field(default=None, min_length=1, max_length=100)


class OrganizationResponse(BaseModel):
    """组织响应体。"""

    id: int
    name: str
    owner_id: int
    # 当前用户在该组织中的角色（列表 / 详情接口返回）
    my_role: OrganizationRole | None = None
    created_at: datetime
    updated_at: datetime


class MemberResponse(BaseModel):
    """组织成员响应体。"""

    id: int
    user_id: int
    email: str
    nickname: str = ""
    role: OrganizationRole
    status: str
    joined_at: datetime


class InviteCreate(BaseModel):
    """创建邀请请求体：按已注册用户邮箱精确查找。"""

    invitee_email: EmailStr = Field(..., description="被邀请人的注册邮箱")


class InviteResponse(BaseModel):
    """邀请记录响应体。"""

    id: int
    org_id: int
    inviter_id: int
    invitee_user_id: int
    invitee_email: str
    role: OrganizationRole
    status: InviteStatus
    expires_at: datetime
    responded_at: datetime | None = None
    created_at: datetime
