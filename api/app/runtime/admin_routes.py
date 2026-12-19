"""系统管理后台路由：系统概览、用户列表 / 详情、组织列表 / 详情，以及默认模型与额度管理。"""
from fastapi import APIRouter, Query, status

from app.runtime.deps import AdminDep, DBSession
from app.service.admin_service import AdminService
from app.service.default_model_service import DefaultModelAdminService
from app.types.admin import (
    AdminOrgDetail,
    AdminOrgItem,
    AdminOverviewResponse,
    AdminUserDetail,
    AdminUserItem,
    PageResponse,
)
from app.types.auth import UserRole
from app.types.default_model import (
    AdminAdjustmentItem,
    AdminDefaultModelResponse,
    AdminDefaultModelUpdate,
    AdminQuotaAdjustResult,
    AdminUsageLogItem,
    AdminUserQuotaItem,
    AdminUserQuotaUpdate,
    QuotaAdjustRequest,
    QuotaPolicyPayload,
    QuotaPolicyResponse,
    ResetUsageRequest,
    RollbackUsageRequest,
)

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


# ---- 全局默认大模型与用户额度 --------------------------------------------


@router.get(
    "/default-model",
    response_model=AdminDefaultModelResponse,
    summary="查看全局默认模型配置",
)
async def get_default_model(
    db: DBSession,
    admin: AdminDep,
) -> AdminDefaultModelResponse:
    """查看全局默认大模型配置（api_key 仅脱敏）。"""
    del admin
    return await DefaultModelAdminService(db).get_default_model()


@router.put(
    "/default-model",
    response_model=AdminDefaultModelResponse,
    summary="新增 / 更新全局默认模型配置",
)
async def set_default_model(
    req: AdminDefaultModelUpdate,
    db: DBSession,
    admin: AdminDep,
) -> AdminDefaultModelResponse:
    """首次配置必须填写 api_key；已配置时留空保持原值。"""
    return await DefaultModelAdminService(db).set_default_model(admin.id, req)


@router.delete(
    "/default-model",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="清空全局默认模型配置",
)
async def clear_default_model(
    db: DBSession,
    admin: AdminDep,
) -> None:
    """清空全局默认模型配置（幂等）。"""
    del admin
    await DefaultModelAdminService(db).clear_default_model()


@router.get(
    "/default-model/quota-policy",
    response_model=QuotaPolicyResponse,
    summary="查看全局默认额度策略",
)
async def get_quota_policy(
    db: DBSession,
    admin: AdminDep,
) -> QuotaPolicyResponse:
    """读取全局默认额度策略（初始三项均为 0）。"""
    del admin
    return await DefaultModelAdminService(db).get_quota_policy()


@router.put(
    "/default-model/quota-policy",
    response_model=QuotaPolicyResponse,
    summary="全量覆盖全局默认额度策略",
)
async def set_quota_policy(
    req: QuotaPolicyPayload,
    db: DBSession,
    admin: AdminDep,
) -> QuotaPolicyResponse:
    """全量覆盖全局默认额度策略（null 表示不限制，修改后对跟随全局用户立即生效）。"""
    return await DefaultModelAdminService(db).set_quota_policy(admin.id, req)


@router.get(
    "/default-model/user-quotas",
    response_model=PageResponse[AdminUserQuotaItem],
    summary="用户额度列表",
)
async def list_user_quotas(
    db: DBSession,
    admin: AdminDep,
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=20, ge=1, le=100, description="每页条数"),
    keyword: str = Query(default="", max_length=100, description="邮箱 / 昵称关键词"),
) -> PageResponse[AdminUserQuotaItem]:
    """分页查询未删除用户的生效额度 / 已用 / 剩余。"""
    del admin
    return await DefaultModelAdminService(db).list_user_quotas(
        page=page, page_size=page_size, keyword=keyword
    )


@router.put(
    "/default-model/user-quotas/{user_id}",
    response_model=AdminUserQuotaItem,
    summary="设置用户自定义额度",
)
async def set_user_quota(
    user_id: int,
    req: AdminUserQuotaUpdate,
    db: DBSession,
    admin: AdminDep,
) -> AdminUserQuotaItem:
    """整行覆盖用户自定义额度（行存在即进入自定义模式）。"""
    return await DefaultModelAdminService(db).set_user_quota(admin.id, user_id, req)


@router.delete(
    "/default-model/user-quotas/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="恢复用户跟随全局额度",
)
async def reset_user_quota(
    user_id: int,
    db: DBSession,
    admin: AdminDep,
) -> None:
    """删除用户自定义额度，恢复跟随全局默认策略（幂等）。"""
    del admin
    await DefaultModelAdminService(db).reset_user_quota(user_id)


@router.post(
    "/default-model/user-quotas/{user_id}/grant",
    response_model=AdminQuotaAdjustResult,
    summary="赠送通用余量",
)
async def grant_quota(
    user_id: int,
    req: QuotaAdjustRequest,
    db: DBSession,
    admin: AdminDep,
) -> AdminQuotaAdjustResult:
    """给用户通用余量增加 tokens（原跟随全局则先转为自定义模式）。"""
    return await DefaultModelAdminService(db).grant_total_quota(
        admin.id, user_id, "grant", req.tokens, req.remark
    )


@router.post(
    "/default-model/user-quotas/{user_id}/recharge",
    response_model=AdminQuotaAdjustResult,
    summary="充值通用余量",
)
async def recharge_quota(
    user_id: int,
    req: QuotaAdjustRequest,
    db: DBSession,
    admin: AdminDep,
) -> AdminQuotaAdjustResult:
    """给用户通用余量增加 tokens（与赠送仅调整流水 action 不同）。"""
    return await DefaultModelAdminService(db).grant_total_quota(
        admin.id, user_id, "recharge", req.tokens, req.remark
    )


@router.post(
    "/default-model/user-quotas/{user_id}/reset-usage",
    response_model=AdminQuotaAdjustResult,
    summary="清零用户已用量",
)
async def reset_usage(
    user_id: int,
    req: ResetUsageRequest,
    db: DBSession,
    admin: AdminDep,
) -> AdminQuotaAdjustResult:
    """按范围清零用户已用量（额度限制不变、不删除历史流水）。"""
    return await DefaultModelAdminService(db).reset_usage(
        admin.id, user_id, req.scope, req.remark
    )


@router.get(
    "/default-model/user-quotas/{user_id}/usage-logs",
    response_model=PageResponse[AdminUsageLogItem],
    summary="用户默认模型用量流水",
)
async def list_usage_logs(
    user_id: int,
    db: DBSession,
    admin: AdminDep,
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=20, ge=1, le=100, description="每页条数"),
    include_rolled_back: bool = Query(
        default=True, description="是否展示已回滚记录"
    ),
) -> PageResponse[AdminUsageLogItem]:
    """分页查询某用户的默认模型用量流水。"""
    del admin
    return await DefaultModelAdminService(db).list_usage_logs(
        user_id, page=page, page_size=page_size, include_rolled_back=include_rolled_back
    )


@router.post(
    "/default-model/user-quotas/{user_id}/usage-logs/{log_id}/rollback",
    response_model=AdminQuotaAdjustResult,
    summary="回滚单条用量流水",
)
async def rollback_usage(
    user_id: int,
    log_id: int,
    db: DBSession,
    admin: AdminDep,
    req: RollbackUsageRequest | None = None,
) -> AdminQuotaAdjustResult:
    """回滚一条未回滚的用量流水并扣回计数器。"""
    remark = req.remark if req is not None else None
    return await DefaultModelAdminService(db).rollback_usage(
        admin.id, user_id, log_id, remark
    )


@router.get(
    "/default-model/user-quotas/{user_id}/adjustments",
    response_model=PageResponse[AdminAdjustmentItem],
    summary="用户额度调整流水",
)
async def list_adjustments(
    user_id: int,
    db: DBSession,
    admin: AdminDep,
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=20, ge=1, le=100, description="每页条数"),
) -> PageResponse[AdminAdjustmentItem]:
    """分页查询某用户的额度调整流水。"""
    del admin
    return await DefaultModelAdminService(db).list_adjustments(
        user_id, page=page, page_size=page_size
    )
