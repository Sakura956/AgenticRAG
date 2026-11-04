"""用户数据访问层：只负责 users 表的读写，不包含业务规则。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import User


class UserRepo:
    """users 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_email(self, email: str) -> User | None:
        """按邮箱查询未删除用户。"""
        stmt = select(User).where(
            User.email == email,
            User.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: int) -> User | None:
        """按主键查询未删除用户。"""
        stmt = select(User).where(
            User.id == user_id,
            User.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def create(self, email: str, password_hash: str) -> User:
        """创建用户并 flush 以拿到自增主键（是否 commit 由上层决定）。"""
        user = User(email=email, password_hash=password_hash)
        self.db.add(user)
        await self.db.flush()
        return user