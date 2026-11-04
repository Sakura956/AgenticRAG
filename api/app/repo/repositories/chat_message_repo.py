"""消息数据访问层：只负责 chat_messages 表的读写。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import ChatMessage


class ChatMessageRepo:
    """chat_messages 表的查询与写入，承载多轮记忆。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(
        self,
        conversation_id: int,
        user_id: int,
        role: str,
        content: str,
        sources: dict | None = None,
    ) -> ChatMessage:
        """新增一条消息并 flush 以拿到自增主键。"""
        message = ChatMessage(
            conversation_id=conversation_id,
            user_id=user_id,
            role=role,
            content=content,
            sources=sources,
        )
        self.db.add(message)
        await self.db.flush()
        return message

    async def list_by_conversation(
        self, user_id: int, conversation_id: int
    ) -> list[ChatMessage]:
        """按会话返回全部未删除消息（按时间升序，供多轮渲染 / 记忆完整回溯）。"""
        stmt = (
            select(ChatMessage)
            .where(
                ChatMessage.conversation_id == conversation_id,
                ChatMessage.user_id == user_id,
                ChatMessage.is_deleted.is_(False),
            )
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_recent(
        self, user_id: int, conversation_id: int, limit: int
    ) -> list[ChatMessage]:
        """返回某会话最近 limit 条消息（按时间升序），供多轮记忆注入。

        先按时间倒序取最新 limit 条，再反转为升序，保证返回结果时间有序。
        """
        stmt = (
            select(ChatMessage)
            .where(
                ChatMessage.conversation_id == conversation_id,
                ChatMessage.user_id == user_id,
                ChatMessage.is_deleted.is_(False),
            )
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        rows = list(result.scalars().all())
        rows.reverse()
        return rows