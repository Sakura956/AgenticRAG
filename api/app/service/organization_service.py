"""组织业务逻辑：组织 CRUD、成员管理、站内邀请、通知联动。"""
from datetime import datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.document_repo import DocumentRepo
from app.repo.repositories.folder_repo import FolderRepo
from app.repo.repositories.notification_repo import NotificationRepo
from app.repo.repositories.organization_invite_repo import OrganizationInviteRepo
from app.repo.repositories.organization_member_repo import OrganizationMemberRepo
from app.repo.repositories.organization_repo import OrganizationRepo
from app.repo.repositories.user_repo import UserRepo
from app.repo.db.models import (
    Organization,
    OrganizationInvite,
    OrganizationMember,
)
from app.repo.queue import enqueue_cleanup_document
from app.service.notification_service import NotificationService
from app.types.notification import NotificationType
from app.types.organization import (
    InviteCreate,
    InviteResponse,
    InviteStatus,
    MemberResponse,
    OrganizationCreate,
    OrganizationResponse,
    OrganizationRole,
    OrganizationUpdate,
)

# 邀请有效期（天）
_INVITE_EXPIRE_DAYS = 7


def _to_org_response(
    org: Organization, role: str | None = None
) -> OrganizationResponse:
    """组织 ORM → 响应模型。"""
    return OrganizationResponse(
        id=org.id,
        name=org.name,
        owner_id=org.owner_id,
        my_role=OrganizationRole(role) if role else None,
        created_at=org.created_at,
        updated_at=org.updated_at,
    )


def _to_invite_response(invite: OrganizationInvite, invitee_email: str) -> InviteResponse:
    """邀请 ORM → 响应模型。"""
    return InviteResponse(
        id=invite.id,
        org_id=invite.org_id,
        inviter_id=invite.inviter_id,
        invitee_user_id=invite.invitee_user_id,
        invitee_email=invitee_email,
        role=OrganizationRole(invite.role),
        status=InviteStatus(invite.status),
        expires_at=invite.expires_at,
        responded_at=invite.responded_at,
        created_at=invite.created_at,
    )


class OrganizationService:
    """组织相关的业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.org_repo = OrganizationRepo(db)
        self.member_repo = OrganizationMemberRepo(db)
        self.invite_repo = OrganizationInviteRepo(db)
        self.user_repo = UserRepo(db)
        self.doc_repo = DocumentRepo(db)
        self.folder_repo = FolderRepo(db)
        self.notification_repo = NotificationRepo(db)

    # ---- 权限校验 --------------------------------------------------------

    async def require_member(
        self, org_id: int, user_id: int
    ) -> tuple[Organization, OrganizationMember]:
        """校验组织存在且当前用户是 active 成员，否则抛 404 / 403。"""
        org = await self.org_repo.get_by_id(org_id)
        if org is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="组织不存在"
            )
        membership = await self.member_repo.get_membership(org_id, user_id)
        if membership is None or membership.status != "active":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="无权访问该组织"
            )
        return org, membership

    async def require_owner(
        self, org_id: int, user_id: int
    ) -> tuple[Organization, OrganizationMember]:
        """校验当前用户是组织 owner，否则抛 403。"""
        org, membership = await self.require_member(org_id, user_id)
        if membership.role != OrganizationRole.OWNER.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅组织管理员可执行该操作",
            )
        return org, membership

    # ---- 组织 CRUD -------------------------------------------------------

    async def create_org_in_session(self, user_id: int, name: str) -> Organization:
        """在当前事务内创建组织并写入 owner 成员（不 commit，供注册复用）。"""
        org = await self.org_repo.create(name.strip(), user_id)
        await self.member_repo.add(org.id, user_id, OrganizationRole.OWNER.value)
        return org

    async def create_org(
        self, user_id: int, req: OrganizationCreate
    ) -> OrganizationResponse:
        """当前登录用户创建组织并成为 owner。"""
        org = await self.create_org_in_session(user_id, req.name)
        await self.db.commit()
        await self.db.refresh(org)
        return _to_org_response(org, OrganizationRole.OWNER.value)

    async def list_my_orgs(self, user_id: int) -> list[OrganizationResponse]:
        """列出当前用户加入的有效组织及角色。"""
        rows = await self.member_repo.list_active_by_user(user_id)
        return [_to_org_response(org, member.role) for org, member in rows]

    async def get_org(self, user_id: int, org_id: int) -> OrganizationResponse:
        """获取组织详情（需为成员）。"""
        org, membership = await self.require_member(org_id, user_id)
        return _to_org_response(org, membership.role)

    async def update_org(
        self, user_id: int, org_id: int, req: OrganizationUpdate
    ) -> OrganizationResponse:
        """修改组织名称（仅 owner）。"""
        org, membership = await self.require_owner(org_id, user_id)
        if req.name is not None:
            org.name = req.name.strip()
        await self.db.commit()
        await self.db.refresh(org)
        return _to_org_response(org, membership.role)

    async def dissolve_org(self, user_id: int, org_id: int) -> None:
        """解散组织：软删组织 / 文件夹 / 文档，撤销待处理邀请并清理向量。"""
        org, _ = await self.require_owner(org_id, user_id)
        folders = await self.folder_repo.list_by_scope(user_id, org_id=org_id)
        docs = await self.doc_repo.list_by_scope(user_id, org_id=org_id)
        for folder in folders:
            await self.folder_repo.soft_delete(folder)
        for doc in docs:
            await self.doc_repo.soft_delete(doc)
        await self.invite_repo.revoke_pending_by_org(org_id)
        await self.org_repo.soft_delete(org)
        await self.db.commit()
        # 提交后再投递清理任务，保证 worker 执行时文档已删除
        for doc in docs:
            await enqueue_cleanup_document(doc.id)

    # ---- 成员管理 --------------------------------------------------------

    async def list_members(self, user_id: int, org_id: int) -> list[MemberResponse]:
        """列出组织有效成员（成员即可查看）。"""
        await self.require_member(org_id, user_id)
        members = await self.member_repo.list_active_by_org(org_id)
        users = {
            u.id: u
            for u in await self.user_repo.get_by_ids([m.user_id for m in members])
        }
        return [
            MemberResponse(
                id=m.id,
                user_id=m.user_id,
                email=users[m.user_id].email if m.user_id in users else "",
                nickname=(
                    (users[m.user_id].nickname or users[m.user_id].email.split("@", 1)[0])
                    if m.user_id in users
                    else ""
                ),
                role=OrganizationRole(m.role),
                status=m.status,
                joined_at=m.joined_at,
            )
            for m in members
        ]

    async def remove_member(
        self, actor_id: int, org_id: int, target_user_id: int
    ) -> None:
        """移除成员（仅 owner；不能移除自己或 owner）。"""
        await self.require_owner(org_id, actor_id)
        if target_user_id == actor_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="不能移除自己"
            )
        membership = await self.member_repo.get_membership(org_id, target_user_id)
        if membership is None or membership.status != "active":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="成员不存在"
            )
        if membership.role == OrganizationRole.OWNER.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="不能移除组织管理员"
            )
        await self.member_repo.set_status(membership, "removed")
        await self.db.commit()

    async def leave(self, user_id: int, org_id: int) -> None:
        """普通成员退出组织（owner 需先解散组织，本期不支持转让）。"""
        _, membership = await self.require_member(org_id, user_id)
        if membership.role == OrganizationRole.OWNER.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="组织管理员不能退出组织，请解散组织",
            )
        await self.member_repo.set_status(membership, "removed")
        await self.db.commit()

    # ---- 邀请 ------------------------------------------------------------

    async def create_invite(
        self, actor_id: int, org_id: int, req: InviteCreate
    ) -> InviteResponse:
        """邀请已注册用户加入组织，并在同一事务内写入站内通知。"""
        org, _ = await self.require_owner(org_id, actor_id)
        invitee = await self.user_repo.get_by_email_ci(str(req.invitee_email))
        if invitee is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="该账号未注册"
            )
        if invitee.id == actor_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="不能邀请自己"
            )
        membership = await self.member_repo.get_membership(org_id, invitee.id)
        if membership is not None and membership.status == "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="该用户已在组织中"
            )
        pending = await self.invite_repo.find_pending(org_id, invitee.id)
        if pending is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="已向该用户发送邀请，等待对方处理",
            )

        inviter = await self.user_repo.get_by_id(actor_id)
        inviter_email = inviter.email if inviter else ""
        expires_at = datetime.utcnow() + timedelta(days=_INVITE_EXPIRE_DAYS)
        invite = await self.invite_repo.create(
            org_id=org_id,
            inviter_id=actor_id,
            invitee_user_id=invitee.id,
            expires_at=expires_at,
        )
        # 同一事务写入站内通知，被邀请人在个人通知中心确认
        await NotificationService(self.db).create(
            user_id=invitee.id,
            notif_type=NotificationType.ORG_INVITE,
            title="组织邀请",
            content=f"{inviter_email} 邀请你加入组织「{org.name}」",
            payload={
                "invite_id": invite.id,
                "org_id": org.id,
                "org_name": org.name,
                "inviter_user_id": actor_id,
                "inviter_email": inviter_email,
            },
            ref_id=invite.id,
            commit=False,
        )
        await self.db.commit()
        await self.db.refresh(invite)
        return _to_invite_response(invite, invitee.email)

    async def list_invites(self, actor_id: int, org_id: int) -> list[InviteResponse]:
        """列出某组织的全部邀请记录（仅 owner）。"""
        await self.require_owner(org_id, actor_id)
        invites = await self.invite_repo.list_by_org(org_id)
        users = {
            u.id: u.email
            for u in await self.user_repo.get_by_ids(
                [i.invitee_user_id for i in invites]
            )
        }
        return [
            _to_invite_response(invite, users.get(invite.invitee_user_id, ""))
            for invite in invites
        ]

    async def revoke_invite(self, actor_id: int, org_id: int, invite_id: int) -> None:
        """撤销待处理邀请（仅 owner）。"""
        await self.require_owner(org_id, actor_id)
        invite = await self.invite_repo.get_by_id(invite_id)
        if invite is None or invite.org_id != org_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="邀请不存在"
            )
        if invite.status != InviteStatus.PENDING.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="仅可撤销待处理邀请"
            )
        affected = await self.invite_repo.transition_status(
            invite_id, InviteStatus.PENDING.value, InviteStatus.REVOKED.value
        )
        if affected == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="邀请状态已变化"
            )
        await self.db.commit()

    async def accept_invite(self, user_id: int, invite_id: int) -> OrganizationResponse:
        """被邀请人同意邀请，加入组织并标记通知已读。"""
        invite, org = await self._load_invite_for_invitee(user_id, invite_id)
        await self._ensure_pending(invite)
        affected = await self.invite_repo.transition_status(
            invite.id,
            InviteStatus.PENDING.value,
            InviteStatus.ACCEPTED.value,
            datetime.utcnow(),
        )
        if affected == 0:
            raise HTTPException(
                status_code=status.HTTP_410_GONE, detail="邀请已失效"
            )
        membership = await self.member_repo.get_membership(org.id, user_id)
        if membership is None:
            membership = await self.member_repo.add(org.id, user_id, invite.role)
        elif membership.status != "active":
            membership = await self.member_repo.activate(membership, invite.role)
        await self.notification_repo.mark_read_by_ref(
            user_id, NotificationType.ORG_INVITE.value, invite.id
        )
        await self.db.commit()
        await self.db.refresh(org)
        return _to_org_response(org, membership.role)

    async def reject_invite(self, user_id: int, invite_id: int) -> InviteResponse:
        """被邀请人拒绝邀请，不加入组织并标记通知已读。"""
        invite, _ = await self._load_invite_for_invitee(user_id, invite_id)
        await self._ensure_pending(invite)
        affected = await self.invite_repo.transition_status(
            invite.id,
            InviteStatus.PENDING.value,
            InviteStatus.REJECTED.value,
            datetime.utcnow(),
        )
        if affected == 0:
            raise HTTPException(
                status_code=status.HTTP_410_GONE, detail="邀请已失效"
            )
        await self.notification_repo.mark_read_by_ref(
            user_id, NotificationType.ORG_INVITE.value, invite.id
        )
        await self.db.commit()
        await self.db.refresh(invite)
        user = await self.user_repo.get_by_id(user_id)
        return _to_invite_response(invite, user.email if user else "")

    async def _load_invite_for_invitee(
        self, user_id: int, invite_id: int
    ) -> tuple[OrganizationInvite, Organization]:
        """加载邀请与组织，并校验操作者就是被邀请人本人。"""
        invite = await self.invite_repo.get_by_id(invite_id)
        if invite is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="邀请不存在"
            )
        if invite.invitee_user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="无权处理该邀请"
            )
        org = await self.org_repo.get_by_id(invite.org_id)
        if org is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="组织不存在"
            )
        return invite, org

    async def _ensure_pending(self, invite: OrganizationInvite) -> None:
        """校验邀请仍为 pending 且未过期；过期则落库标记并返回 410。"""
        now = datetime.utcnow()
        if invite.status != InviteStatus.PENDING.value:
            raise HTTPException(
                status_code=status.HTTP_410_GONE, detail="邀请已失效"
            )
        if invite.expires_at < now:
            await self.invite_repo.transition_status(
                invite.id,
                InviteStatus.PENDING.value,
                InviteStatus.EXPIRED.value,
                now,
            )
            await self.db.commit()
            raise HTTPException(
                status_code=status.HTTP_410_GONE, detail="邀请已过期"
            )
