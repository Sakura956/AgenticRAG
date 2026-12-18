"""文件夹数据访问层：只负责 folders 表的读写。

范围约定：org_id 为 None 表示个人空间（按 user_id 隔离）；非空表示组织空间
（按 org_id 隔离，user_id 仅记录创建者）。
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import Folder


class FolderRepo:
    """folders 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_by_scope(
        self, user_id: int, org_id: int | None = None
    ) -> list[Folder]:
        """列出某范围的全部未删除文件夹（按创建时间升序）。"""
        stmt = select(Folder).where(Folder.is_deleted.is_(False))
        if org_id is None:
            # 个人空间：只查本人且未归属组织的文件夹
            stmt = stmt.where(Folder.user_id == user_id, Folder.org_id.is_(None))
        else:
            # 组织空间：全体成员共享，不再按创建者过滤
            stmt = stmt.where(Folder.org_id == org_id)
        stmt = stmt.order_by(Folder.created_at.asc())
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_in_scope(
        self, user_id: int, folder_id: int, org_id: int | None = None
    ) -> Folder | None:
        """按主键查询某范围内的未删除文件夹。"""
        stmt = select(Folder).where(
            Folder.id == folder_id,
            Folder.is_deleted.is_(False),
        )
        if org_id is None:
            stmt = stmt.where(Folder.user_id == user_id, Folder.org_id.is_(None))
        else:
            stmt = stmt.where(Folder.org_id == org_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def create(
        self,
        user_id: int,
        name: str,
        description: str | None,
        org_id: int | None = None,
    ) -> Folder:
        """创建文件夹并 flush 以拿到自增主键（是否 commit 由上层决定）。"""
        folder = Folder(
            user_id=user_id,
            org_id=org_id,
            name=name,
            description=description,
        )
        self.db.add(folder)
        await self.db.flush()
        return folder

    async def soft_delete(self, folder: Folder) -> None:
        """软删除一条文件夹。"""
        folder.is_deleted = True
        await self.db.flush()
