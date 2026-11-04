"""会话数据访问层：只负责 conversations 表的读写。"""
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import Conversation


class ConversationRepo:
    """conversations 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_by_user(self, user_id: int) -> list[Conversation]:
        """列出某用户的全部未删除会话（按更新时间倒序，最近对话在前）。"""
        stmt = (
            select(Conversation)
            .where(Conversation.user_id == user_id, Conversation.is_deleted.is_(False))
            .order_by(Conversation.updated_at.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_owned(self, user_id: int, conversation_id: int) -> Conversation | None:
        """按主键查询某用户的一条未删除会话（校验归属）。"""
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def create(self, user_id: int, title: str) -> Conversation:
        """创建会话并 flush 以拿到自增主键（是否 commit 由上层决定）。"""
        conversation = Conversation(user_id=user_id, title=title)
        self.db.add(conversation)
        await self.db.flush()
        return conversation

    async def soft_delete(self, conversation: Conversation) -> None:
        """软删除一条会话。"""
        conversation.is_deleted = True
        await self.db.flush()

    async def touch(self, user_id: int, conversation_id: int) -> None:
        """把会话的 updated_at 刷新为当前时间。

        会话列表按 updated_at 倒序排列；若不刷新，新消息不会让会话浮到顶部。
        用 UPDATE 而不是改 ORM 对象，避免与同一事务内的消息写入产生额外 SELECT。
        """
        stmt = (
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
                Conversation.is_deleted.is_(False),
            )
            .values(updated_at=func.now())
        )
        await self.db.execute(stmt)