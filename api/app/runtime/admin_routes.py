"""系统管理后台路由：系统概览、用户列表 / 详情、组织列表 / 详情（只读）。"""
from fastapi import APIRouter, Query

from app.runtime.deps import AdminDep, DBSession
from app.service.admin_service import AdminService
from app.types.admin import (
    AdminOrgDetail,
    AdminOrgItem,
    AdminOverviewResponse,
    AdminUserDetail,
    AdminUserItem,
    PageResponse,
)
from app.types.auth import UserRole

router = APIRouter(prefix="/admin", tags=["系统管理"])


@router.get("/overview", response_model=AdminOverviewResponse, summary="系统概览")
async def overview(
    db: DBSession,
    admin: AdminDep,
) -> AdminOverviewResponse:
    """返回全系统用户 / 组织 / 文档等统计指标。"""
    del admin
    return await AdminService(db).get_overview()


@router.get(
    "/users",
    response_model=PageResponse[AdminUserItem],
    summary="用户列表（系统管理员）",
)
async def list_users(
    db: DBSession,
    admin: AdminDep,
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=20, ge=1, le=100, description="每页条数"),
    keyword: str = Query(default="", max_length=100, description="邮箱 / 昵称关键词"),
    role: UserRole | None = Query(default=None, description="按平台角色筛选"),
    include_deleted: bool = Query(default=False, description="是否包含已删除用户"),
) -> PageResponse[AdminUserItem]:
    """分页查询全系统用户，支持关键词搜索与角色筛选。"""
    del admin
    return await AdminService(db).list_users(
        page=page,
        page_size=page_size,
        keyword=keyword,
        role=role,
        include_deleted=include_deleted,
    )


@router.get(
    "/users/{user_id}",
    response_model=AdminUserDetail,
    summary="用户详情（系统管理员）",
)
async def get_user_detail(
    user_id: int,
    db: DBSession,
    admin: AdminDep,
) -> AdminUserDetail:
    """查看用户基本信息、组织归属与个人资源统计。"""
    del admin
    return await AdminService(db).get_user_detail(user_id)


@router.get(
    "/organizations",
    response_model=PageResponse[AdminOrgItem],
    summary="组织列表（系统管理员）",
)
async def list_organizations(
    db: DBSession,
    admin: AdminDep,
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=20, ge=1, le=100, description="每页条数"),
    keyword: str = Query(default="", max_length=100, description="组织名 / owner 关键词"),
    include_deleted: bool = Query(default=False, description="是否包含已解散组织"),
) -> PageResponse[AdminOrgItem]:
    """分页查询全系统组织，支持关键词搜索。"""
    del admin
    return await AdminService(db).list_organizations(
        page=page,
        page_size=page_size,
        keyword=keyword,
        include_deleted=include_deleted,
    )


@router.get(
    "/organizations/{org_id}",
    response_model=AdminOrgDetail,
    summary="组织详情（系统管理员）",
)
async def get_organization_detail(
    org_id: int,
    db: DBSession,
    admin: AdminDep,
) -> AdminOrgDetail:
    """查看组织基本信息、成员列表与资源统计。"""
    del admin
    return await AdminService(db).get_organization_detail(org_id)
