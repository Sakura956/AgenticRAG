"""组织数据访问层：只负责 organizations 表的读写。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import Organization


class OrganizationRepo:
    """organizations 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, name: str, owner_id: int) -> Organization:
        """创建组织并 flush 以拿到自增主键。"""
        org = Organization(name=name, owner_id=owner_id)
        self.db.add(org)
        await self.db.flush()
        return org

    async def get_by_id(self, org_id: int) -> Organization | None:
        """按主键查询未删除组织。"""
        stmt = select(Organization).where(
            Organization.id == org_id,
            Organization.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def soft_delete(self, org: Organization) -> None:
        """软删除组织（解散）。"""
        org.is_deleted = True
        await self.db.flush()
