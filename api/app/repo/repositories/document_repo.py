"""文档数据访问层：只负责 documents 表的读写。

范围约定：org_id 为 None 表示个人空间（按 user_id 隔离）；非空表示组织空间
（按 org_id 隔离，user_id 记录上传者）。
"""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import Document, DocumentStatus


class DocumentRepo:
    """documents 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_by_scope(
        self,
        user_id: int,
        org_id: int | None = None,
        folder_id: int | None = None,
    ) -> list[Document]:
        """列出某范围的未删除文档（可选按文件夹过滤），按创建时间倒序。"""
        stmt = select(Document).where(Document.is_deleted.is_(False))
        if org_id is None:
            stmt = stmt.where(Document.user_id == user_id, Document.org_id.is_(None))
        else:
            stmt = stmt.where(Document.org_id == org_id)
        if folder_id is not None:
            stmt = stmt.where(Document.folder_id == folder_id)
        stmt = stmt.order_by(Document.created_at.desc())
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_in_scope(
        self, user_id: int, document_id: int, org_id: int | None = None
    ) -> Document | None:
        """按主键查询某范围的未删除文档（校验范围归属）。"""
        stmt = select(Document).where(
            Document.id == document_id,
            Document.is_deleted.is_(False),
        )
        if org_id is None:
            stmt = stmt.where(Document.user_id == user_id, Document.org_id.is_(None))
        else:
            stmt = stmt.where(Document.org_id == org_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_any(self, document_id: int) -> Document | None:
        """按主键查询任意文档（供 worker 使用，不校验范围归属）。"""
        stmt = select(Document).where(Document.id == document_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def find_active_by_hash(
        self, user_id: int, file_hash: str, org_id: int | None = None
    ) -> Document | None:
        """查询某范围内是否已存在未删除的同哈希文档（文件级去重）。"""
        stmt = select(Document).where(
            Document.file_hash == file_hash,
            Document.is_deleted.is_(False),
        )
        if org_id is None:
            stmt = stmt.where(Document.user_id == user_id, Document.org_id.is_(None))
        else:
            stmt = stmt.where(Document.org_id == org_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def add(self, document: Document) -> Document:
        """新增文档并 flush 以拿到自增主键。"""
        self.db.add(document)
        await self.db.flush()
        return document

    async def find_active_by_filename(
        self,
        user_id: int,
        filename: str,
        folder_id: int | None,
        org_id: int | None = None,
    ) -> list[Document]:
        """查找同范围 / 同文件夹下的同名未删除文档（重新上传 = 更新场景）。"""
        stmt = select(Document).where(
            Document.filename == filename,
            Document.is_deleted.is_(False),
        )
        if org_id is None:
            stmt = stmt.where(Document.user_id == user_id, Document.org_id.is_(None))
        else:
            stmt = stmt.where(Document.org_id == org_id)
        if folder_id is None:
            stmt = stmt.where(Document.folder_id.is_(None))
        else:
            stmt = stmt.where(Document.folder_id == folder_id)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def soft_delete(self, document: Document) -> None:
        """软删除单条文档（is_deleted=1，生成列 active_file_hash 随之置 NULL）。"""
        document.is_deleted = True
        await self.db.flush()

    async def list_active_ids(
        self, user_id: int, org_id: int | None = None
    ) -> set[int]:
        """返回某范围的全部未删除文档 id 集合（检索侧删除一致性过滤）。"""
        stmt = select(Document.id).where(Document.is_deleted.is_(False))
        if org_id is None:
            stmt = stmt.where(Document.user_id == user_id, Document.org_id.is_(None))
        else:
            stmt = stmt.where(Document.org_id == org_id)
        result = await self.db.execute(stmt)
        return set(result.scalars().all())

    async def set_status(
        self,
        document: Document,
        status: DocumentStatus,
        chunk_count: int | None = None,
        indexed_at: datetime | None = None,
    ) -> None:
        """更新文档的解析状态（可选同步更新 chunk_count / indexed_at）。"""
        document.parse_status = status.value
        if chunk_count is not None:
            document.chunk_count = chunk_count
        if indexed_at is not None:
            document.indexed_at = indexed_at
        elif status is DocumentStatus.INDEXED and document.indexed_at is None:
            # 入库完成时自动记录时间
            document.indexed_at = datetime.utcnow()
        await self.db.flush()
