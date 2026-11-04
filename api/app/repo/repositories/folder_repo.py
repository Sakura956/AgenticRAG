"""文件夹数据访问层：只负责 folders 表的读写。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import Folder


class FolderRepo:
    """folders 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_by_user(self, user_id: int) -> list[Folder]:
        """列出某用户的全部未删除文件夹（按创建时间升序）。"""
        stmt = (
            select(Folder)
            .where(Folder.user_id == user_id, Folder.is_deleted.is_(False))
            .order_by(Folder.created_at.asc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id(self, user_id: int, folder_id: int) -> Folder | None:
        """按主键查询某用户的一条未删除文件夹。"""
        stmt = select(Folder).where(
            Folder.id == folder_id,
            Folder.user_id == user_id,
            Folder.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def create(self, user_id: int, name: str, description: str | None) -> Folder:
        """创建文件夹并 flush 以拿到自增主键（是否 commit 由上层决定）。"""
        folder = Folder(user_id=user_id, name=name, description=description)
        self.db.add(folder)
        await self.db.flush()
        return folder

    async def soft_delete(self, folder: Folder) -> None:
        """软删除一条文件夹。"""
        folder.is_deleted = True
        await self.db.flush()