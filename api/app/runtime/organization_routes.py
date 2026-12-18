"""组织路由：组织 CRUD、成员管理、站内邀请与邀请处理。"""
from fastapi import APIRouter, Depends, status

from app.runtime.deps import DBSession, get_current_user
from app.service.organization_service import OrganizationService
from app.types.auth import UserResponse
from app.types.organization import (
    InviteCreate,
    InviteResponse,
    MemberResponse,
    OrganizationCreate,
    OrganizationResponse,
    OrganizationUpdate,
)

# 组织资源路由（/orgs）
router = APIRouter(prefix="/orgs", tags=["组织"])

# 邀请处理路由（/invites/{invite_id}/accept|reject）
invites_router = APIRouter(prefix="/invites", tags=["组织"])


@router.get("", response_model=list[OrganizationResponse], summary="我的组织列表")
async def list_my_orgs(
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> list[OrganizationResponse]:
    """列出当前用户加入的有效组织及角色。"""
    return await OrganizationService(db).list_my_orgs(user.id)


@router.post(
    "",
    response_model=OrganizationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建组织",
)
async def create_org(
    req: OrganizationCreate,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> OrganizationResponse:
    """创建组织并成为组织管理员（owner）。"""
    return await OrganizationService(db).create_org(user.id, req)


@router.get("/{org_id}", response_model=OrganizationResponse, summary="组织详情")
async def get_org(
    org_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> OrganizationResponse:
    """查询组织详情（需为组织成员）。"""
    return await OrganizationService(db).get_org(user.id, org_id)


@router.put("/{org_id}", response_model=OrganizationResponse, summary="修改组织")
async def update_org(
    org_id: int,
    req: OrganizationUpdate,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> OrganizationResponse:
    """修改组织名称（仅 owner）。"""
    return await OrganizationService(db).update_org(user.id, org_id, req)


@router.delete("/{org_id}", status_code=status.HTTP_204_NO_CONTENT, summary="解散组织")
async def dissolve_org(
    org_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """解散组织并清理组织知识库（仅 owner）。"""
    await OrganizationService(db).dissolve_org(user.id, org_id)


@router.get(
    "/{org_id}/members",
    response_model=list[MemberResponse],
    summary="组织成员列表",
)
async def list_members(
    org_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> list[MemberResponse]:
    """列出组织有效成员。"""
    return await OrganizationService(db).list_members(user.id, org_id)


@router.delete(
    "/{org_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="移除成员",
)
async def remove_member(
    org_id: int,
    user_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """移除组织成员（仅 owner）。"""
    await OrganizationService(db).remove_member(user.id, org_id, user_id)


@router.post(
    "/{org_id}/leave",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="退出组织",
)
async def leave_org(
    org_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """普通成员退出组织。"""
    await OrganizationService(db).leave(user.id, org_id)


@router.post(
    "/{org_id}/invites",
    response_model=InviteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="邀请已注册用户加入组织",
)
async def create_invite(
    org_id: int,
    req: InviteCreate,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> InviteResponse:
    """按注册邮箱邀请已注册用户，并写入被邀请人的站内通知。"""
    return await OrganizationService(db).create_invite(user.id, org_id, req)


@router.get(
    "/{org_id}/invites",
    response_model=list[InviteResponse],
    summary="组织邀请列表",
)
async def list_invites(
    org_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> list[InviteResponse]:
    """列出组织的邀请记录（仅 owner）。"""
    return await OrganizationService(db).list_invites(user.id, org_id)


@router.delete(
    "/{org_id}/invites/{invite_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="撤销邀请",
)
async def revoke_invite(
    org_id: int,
    invite_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """撤销待处理邀请（仅 owner）。"""
    await OrganizationService(db).revoke_invite(user.id, org_id, invite_id)


@invites_router.post(
    "/{invite_id}/accept",
    response_model=OrganizationResponse,
    summary="同意组织邀请",
)
async def accept_invite(
    invite_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> OrganizationResponse:
    """被邀请人同意邀请并加入组织。"""
    return await OrganizationService(db).accept_invite(user.id, invite_id)


@invites_router.post(
    "/{invite_id}/reject",
    response_model=InviteResponse,
    summary="拒绝组织邀请",
)
async def reject_invite(
    invite_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> InviteResponse:
    """被邀请人拒绝邀请。"""
    return await OrganizationService(db).reject_invite(user.id, invite_id)
