"""组织邀请数据访问层：只负责 organization_invites 表的读写。"""
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import OrganizationInvite


class OrganizationInviteRepo:
    """organization_invites 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        org_id: int,
        inviter_id: int,
        invitee_user_id: int,
        expires_at: datetime,
        role: str = "member",
    ) -> OrganizationInvite:
        """创建 pending 邀请并 flush 以拿到自增主键。"""
        invite = OrganizationInvite(
            org_id=org_id,
            inviter_id=inviter_id,
            invitee_user_id=invitee_user_id,
            role=role,
            status="pending",
            expires_at=expires_at,
        )
        self.db.add(invite)
        await self.db.flush()
        return invite

    async def get_by_id(self, invite_id: int) -> OrganizationInvite | None:
        """按主键查询邀请。"""
        stmt = select(OrganizationInvite).where(OrganizationInvite.id == invite_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_ids(self, invite_ids: list[int]) -> list[OrganizationInvite]:
        """按 id 批量查询邀请（通知列表关联状态）。"""
        if not invite_ids:
            return []
        stmt = select(OrganizationInvite).where(
            OrganizationInvite.id.in_(invite_ids)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def find_pending(
        self, org_id: int, invitee_user_id: int
    ) -> OrganizationInvite | None:
        """查询某组织对某用户当前的 pending 邀请。"""
        stmt = select(OrganizationInvite).where(
            OrganizationInvite.org_id == org_id,
            OrganizationInvite.invitee_user_id == invitee_user_id,
            OrganizationInvite.status == "pending",
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_org(self, org_id: int) -> list[OrganizationInvite]:
        """列出某组织的全部邀请（按创建时间倒序）。"""
        stmt = (
            select(OrganizationInvite)
            .where(OrganizationInvite.org_id == org_id)
            .order_by(OrganizationInvite.created_at.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def transition_status(
        self,
        invite_id: int,
        from_status: str,
        to_status: str,
        responded_at: datetime | None = None,
    ) -> int:
        """条件更新邀请状态，返回受影响行数（防并发重复处理）。"""
        values: dict = {"status": to_status}
        if responded_at is not None:
            values["responded_at"] = responded_at
        stmt = (
            update(OrganizationInvite)
            .where(
                OrganizationInvite.id == invite_id,
                OrganizationInvite.status == from_status,
            )
            .values(**values)
        )
        result = await self.db.execute(stmt)
        await self.db.flush()
        return int(result.rowcount or 0)

    async def revoke_pending_by_org(self, org_id: int) -> None:
        """解散组织时把该组织所有 pending 邀请置为 revoked。"""
        stmt = (
            update(OrganizationInvite)
            .where(
                OrganizationInvite.org_id == org_id,
                OrganizationInvite.status == "pending",
            )
            .values(status="revoked")
        )
        await self.db.execute(stmt)
        await self.db.flush()
