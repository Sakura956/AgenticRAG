"""系统管理后台相关的响应模型（只读统计，不暴露任何敏感字段）。"""
from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel

from app.types.auth import UserRole

# 分页响应中的条目类型
T = TypeVar("T")


class PageResponse(BaseModel, Generic[T]):
    """统一分页响应结构。"""

    items: list[T]
    total: int
    page: int
    page_size: int


class AdminOverviewResponse(BaseModel):
    """系统概览统计。"""

    user_total: int
    user_new_7d: int
    user_new_30d: int
    admin_total: int
    org_total: int
    org_deleted_total: int
    document_total: int
    document_indexed_total: int
    chunk_total: int
    conversation_total: int
    message_total: int
    model_config_total: int


class AdminUserItem(BaseModel):
    """用户列表条目。"""

    id: int
    email: str
    nickname: str
    role: UserRole
    is_deleted: bool
    # 加入的有效组织数
    org_count: int
    # 创建的组织数（未解散）
    owned_org_count: int
    # 上传的文档数（未删除）
    document_count: int
    last_login_at: datetime | None = None
    created_at: datetime


class AdminUserStats(BaseModel):
    """用户个人空间资源统计。"""

    folder_count: int
    document_count: int
    document_indexed_count: int
    chunk_count: int
    conversation_count: int
    model_config_count: int


class AdminOwnedOrgItem(BaseModel):
    """用户创建的组织条目。"""

    id: int
    name: str
    is_deleted: bool
    member_count: int
    document_count: int
    created_at: datetime


class AdminJoinedOrgItem(BaseModel):
    """用户加入的组织条目。"""

    org_id: int
    org_name: str
    role: str
    status: str
    joined_at: datetime


class AdminUserDetail(BaseModel):
    """用户详情。"""

    id: int
    email: str
    nickname: str
    role: UserRole
    is_deleted: bool
    last_login_at: datetime | None = None
    created_at: datetime
    owned_orgs: list[AdminOwnedOrgItem]
    joined_orgs: list[AdminJoinedOrgItem]
    stats: AdminUserStats


class AdminOrgItem(BaseModel):
    """组织列表条目。"""

    id: int
    name: str
    is_deleted: bool
    owner_id: int
    owner_email: str | None = None
    owner_nickname: str | None = None
    member_count: int
    document_count: int
    created_at: datetime


class AdminOrgMember(BaseModel):
    """组织详情中的成员条目。"""

    user_id: int
    email: str | None = None
    nickname: str | None = None
    role: str
    status: str
    joined_at: datetime


class AdminOrgStats(BaseModel):
    """组织资源统计。"""

    folder_count: int
    document_count: int
    document_indexed_count: int
    chunk_count: int
    model_config_count: int


class AdminOrgDetail(BaseModel):
    """组织详情。"""

    id: int
    name: str
    is_deleted: bool
    owner_id: int
    owner_email: str | None = None
    owner_nickname: str | None = None
    created_at: datetime
    members: list[AdminOrgMember]
    stats: AdminOrgStats
