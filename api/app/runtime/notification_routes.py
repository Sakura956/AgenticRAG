"""站内通知路由：列表、未读数、单条已读、全部已读。"""
from fastapi import APIRouter, Depends, Query, status

from app.runtime.deps import DBSession, get_current_user
from app.service.notification_service import NotificationService
from app.types.auth import UserResponse
from app.types.notification import NotificationResponse, UnreadCountResponse

router = APIRouter(prefix="/notifications", tags=["通知"])


@router.get("", response_model=list[NotificationResponse], summary="通知列表")
async def list_notifications(
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
    unread_only: bool = Query(default=False, description="仅看未读"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[NotificationResponse]:
    """查询当前用户的通知列表（org_invite 附带邀请状态）。"""
    return await NotificationService(db).list(
        user.id, unread_only=unread_only, limit=limit, offset=offset
    )


@router.get(
    "/unread-count",
    response_model=UnreadCountResponse,
    summary="未读通知数量",
)
async def unread_count(
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> UnreadCountResponse:
    """返回当前用户未读通知数量。"""
    return await NotificationService(db).unread_count(user.id)


@router.post(
    "/{notification_id}/read",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="单条通知标记已读",
)
async def mark_notification_read(
    notification_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """标记单条通知已读（仅本人通知）。"""
    await NotificationService(db).mark_read(user.id, notification_id)


@router.post(
    "/read-all",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="全部通知标记已读",
)
async def mark_all_read(
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """把当前用户全部通知标记已读。"""
    await NotificationService(db).mark_all_read(user.id)
