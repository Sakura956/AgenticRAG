"""用户数据访问层：只负责 users 表的读写，不包含业务规则。"""
from datetime import datetime

from sqlalchemy import func, select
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

    async def get_by_email_ci(self, email: str) -> User | None:
        """按邮箱忽略大小写查询未删除用户（站内邀请使用）。"""
        stmt = select(User).where(
            func.lower(User.email) == email.strip().lower(),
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

    async def get_by_ids(self, user_ids: list[int]) -> list[User]:
        """按 id 批量查询未删除用户（成员 / 邀请列表展示邮箱）。"""
        if not user_ids:
            return []
        stmt = select(User).where(
            User.id.in_(user_ids),
            User.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def create(
        self, email: str, password_hash: str, nickname: str = ""
    ) -> User:
        """创建用户并 flush 以拿到自增主键（是否 commit 由上层决定）。"""
        user = User(email=email, password_hash=password_hash, nickname=nickname)
        self.db.add(user)
        await self.db.flush()
        return user

    async def update_last_login(self, user_id: int, at: datetime | None = None) -> None:
        """更新最近登录成功时间（不修改其他业务字段）。"""
        user = await self.get_by_id(user_id)
        if user is None:
            return
        user.last_login_at = at or datetime.utcnow()
        await self.db.flush()
