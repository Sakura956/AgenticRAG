"""站内通知数据访问层：只负责 notifications 表的读写。"""
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import Notification


class NotificationRepo:
    """notifications 表的查询与写入（所有查询按 user_id 隔离）。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(
        self,
        user_id: int,
        notif_type: str,
        title: str,
        content: str,
        payload: dict[str, Any] | None = None,
        ref_id: int | None = None,
    ) -> Notification:
        """新增一条通知并 flush。"""
        notification = Notification(
            user_id=user_id,
            type=notif_type,
            title=title,
            content=content,
            payload=payload,
            ref_id=ref_id,
        )
        self.db.add(notification)
        await self.db.flush()
        return notification

    async def list_by_user(
        self,
        user_id: int,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Notification]:
        """按用户查询通知列表（新通知在前）。"""
        stmt = select(Notification).where(
            Notification.user_id == user_id,
            Notification.is_deleted.is_(False),
        )
        if unread_only:
            stmt = stmt.where(Notification.is_read.is_(False))
        stmt = (
            stmt.order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def count_unread(self, user_id: int) -> int:
        """统计某用户的未读通知数量。"""
        stmt = select(func.count()).select_from(Notification).where(
            Notification.user_id == user_id,
            Notification.is_deleted.is_(False),
            Notification.is_read.is_(False),
        )
        result = await self.db.execute(stmt)
        return int(result.scalar_one())

    async def get_owned(
        self, user_id: int, notification_id: int
    ) -> Notification | None:
        """查询属于当前用户的单条通知。"""
        stmt = select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == user_id,
            Notification.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def mark_read(self, notification: Notification) -> None:
        """标记单条通知已读。"""
        if not notification.is_read:
            notification.is_read = True
            notification.read_at = datetime.utcnow()
            await self.db.flush()

    async def mark_all_read(self, user_id: int) -> None:
        """把当前用户全部未读通知标记为已读。"""
        stmt = (
            update(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.is_read.is_(False),
                Notification.is_deleted.is_(False),
            )
            .values(is_read=True, read_at=datetime.utcnow())
        )
        await self.db.execute(stmt)
        await self.db.flush()

    async def mark_read_by_ref(
        self, user_id: int, notif_type: str, ref_id: int
    ) -> None:
        """按关联业务 id 把对应通知标记已读（邀请处理完成后调用）。"""
        stmt = (
            update(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.type == notif_type,
                Notification.ref_id == ref_id,
                Notification.is_read.is_(False),
            )
            .values(is_read=True, read_at=datetime.utcnow())
        )
        await self.db.execute(stmt)
        await self.db.flush()
