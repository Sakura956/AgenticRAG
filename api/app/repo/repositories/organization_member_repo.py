"""组织成员数据访问层：只负责 organization_members 表的读写。"""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import Organization, OrganizationMember


class OrganizationMemberRepo:
    """organization_members 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_membership(
        self, org_id: int, user_id: int
    ) -> OrganizationMember | None:
        """查询某用户在某组织中的成员记录（含已移除记录）。"""
        stmt = select(OrganizationMember).where(
            OrganizationMember.org_id == org_id,
            OrganizationMember.user_id == user_id,
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def add(self, org_id: int, user_id: int, role: str) -> OrganizationMember:
        """新增一条 active 成员记录并 flush。"""
        membership = OrganizationMember(
            org_id=org_id,
            user_id=user_id,
            role=role,
            status="active",
            joined_at=datetime.utcnow(),
        )
        self.db.add(membership)
        await self.db.flush()
        return membership

    async def activate(
        self, membership: OrganizationMember, role: str | None = None
    ) -> OrganizationMember:
        """把被移除成员重新激活为 active，并刷新加入时间。"""
        membership.status = "active"
        if role is not None:
            membership.role = role
        membership.joined_at = datetime.utcnow()
        await self.db.flush()
        return membership

    async def set_status(
        self, membership: OrganizationMember, status: str
    ) -> None:
        """更新成员状态（active / removed）。"""
        membership.status = status
        await self.db.flush()

    async def list_active_by_org(self, org_id: int) -> list[OrganizationMember]:
        """列出某组织的全部 active 成员（owner 在前）。"""
        stmt = (
            select(OrganizationMember)
            .where(
                OrganizationMember.org_id == org_id,
                OrganizationMember.status == "active",
            )
            .order_by(OrganizationMember.joined_at.asc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_active_by_user(
        self, user_id: int
    ) -> list[tuple[Organization, OrganizationMember]]:
        """列出用户加入的有效组织（组织未删除且成员 active）。"""
        stmt = (
            select(Organization, OrganizationMember)
            .join(
                OrganizationMember,
                OrganizationMember.org_id == Organization.id,
            )
            .where(
                OrganizationMember.user_id == user_id,
                OrganizationMember.status == "active",
                Organization.is_deleted.is_(False),
            )
            .order_by(OrganizationMember.joined_at.asc())
        )
        result = await self.db.execute(stmt)
        return [(row[0], row[1]) for row in result.all()]
