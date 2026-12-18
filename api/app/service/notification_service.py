"""站内通知业务逻辑：按用户隔离的列表 / 未读数 / 已读管理。"""
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.notification_repo import NotificationRepo
from app.repo.repositories.organization_invite_repo import OrganizationInviteRepo
from app.repo.db.models import Notification
from app.types.notification import (
    NotificationResponse,
    NotificationType,
    UnreadCountResponse,
)


def _to_response(
    notification: Notification, invite_status: str | None = None
) -> NotificationResponse:
    """把 ORM 通知转成响应模型。"""
    return NotificationResponse(
        id=notification.id,
        type=NotificationType(notification.type),
        title=notification.title,
        content=notification.content,
        payload=notification.payload,
        is_read=notification.is_read,
        read_at=notification.read_at,
        invite_status=invite_status,
        created_at=notification.created_at,
    )


class NotificationService:
    """通知中心业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = NotificationRepo(db)

    async def create(
        self,
        user_id: int,
        notif_type: NotificationType | str,
        title: str,
        content: str,
        payload: dict[str, Any] | None = None,
        ref_id: int | None = None,
        commit: bool = True,
    ) -> Notification:
        """通用创建通知方法（组织邀请使用；预留系统公告群发复用）。"""
        type_value = notif_type.value if isinstance(notif_type, NotificationType) else notif_type
        notification = await self.repo.add(
            user_id=user_id,
            notif_type=type_value,
            title=title,
            content=content,
            payload=payload,
            ref_id=ref_id,
        )
        if commit:
            await self.db.commit()
            await self.db.refresh(notification)
        return notification

    async def create_many(
        self,
        user_ids: list[int],
        notif_type: NotificationType | str,
        title: str,
        content: str,
        payload: dict[str, Any] | None = None,
        commit: bool = True,
    ) -> int:
        """批量创建通知（预留：未来系统更新公告按用户群发）。

        返回创建的条数；payload 中如无需按人区分，各用户收到相同内容。
        """
        type_value = notif_type.value if isinstance(notif_type, NotificationType) else notif_type
        count = 0
        for user_id in user_ids:
            await self.repo.add(
                user_id=user_id,
                notif_type=type_value,
                title=title,
                content=content,
                payload=payload,
            )
            count += 1
        if commit:
            await self.db.commit()
        return count

    async def list(
        self,
        user_id: int,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[NotificationResponse]:
        """查询当前用户的通知列表；组织邀请类附带邀请当前状态。"""
        notifications = await self.repo.list_by_user(
            user_id, unread_only=unread_only, limit=limit, offset=offset
        )
        invite_ids = [
            n.ref_id
            for n in notifications
            if n.type == NotificationType.ORG_INVITE.value and n.ref_id is not None
        ]
        invite_map = {
            invite.id: invite.status
            for invite in await OrganizationInviteRepo(self.db).get_by_ids(invite_ids)
        }
        return [
            _to_response(n, invite_map.get(n.ref_id) if n.type == NotificationType.ORG_INVITE.value else None)
            for n in notifications
        ]

    async def unread_count(self, user_id: int) -> UnreadCountResponse:
        """返回当前用户未读通知数量。"""
        return UnreadCountResponse(count=await self.repo.count_unread(user_id))

    async def mark_read(self, user_id: int, notification_id: int) -> None:
        """单条通知标记已读（仅允许操作自己的通知）。"""
        notification = await self.repo.get_owned(user_id, notification_id)
        if notification is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="通知不存在"
            )
        await self.repo.mark_read(notification)
        await self.db.commit()

    async def mark_all_read(self, user_id: int) -> None:
        """当前用户全部通知标记已读。"""
        await self.repo.mark_all_read(user_id)
        await self.db.commit()
