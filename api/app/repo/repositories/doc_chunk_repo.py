"""文档切片数据访问层：只负责 doc_chunks 表的读写。"""
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import DocChunk, Document


class DocChunkRepo:
    """doc_chunks 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add_many(self, chunks: list[DocChunk]) -> None:
        """批量写入 chunk（flush 以便在同一事务内可查询计数）。"""
        self.db.add_all(chunks)
        await self.db.flush()

    async def count_by_document(self, document_id: int) -> int:
        """统计某文档的未删除 chunk 数量。"""
        stmt = select(func.count()).select_from(DocChunk).where(
            DocChunk.document_id == document_id,
            DocChunk.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return int(result.scalar_one())

    async def soft_delete_by_document(self, document_id: int) -> None:
        """软删除某文档的全部 chunk（阶段 6 清理）。"""
        stmt = (
            update(DocChunk)
            .where(
                DocChunk.document_id == document_id,
                DocChunk.is_deleted.is_(False),
            )
            .values(is_deleted=True)
        )
        await self.db.execute(stmt)

    async def list_for_bm25(
        self,
        user_id: int,
        folder_id: int | None = None,
        org_id: int | None = None,
    ) -> list[dict]:
        """加载某范围（可选文件夹）的全部未删除 chunk，附带 filename。

        个人范围按 user_id 且 org_id IS NULL 过滤；组织范围按 org_id 过滤，
        不再限制上传者，保证全体成员共享组织知识库。
        """
        stmt = (
            select(
                DocChunk.id,
                DocChunk.document_id,
                DocChunk.user_id,
                DocChunk.org_id,
                DocChunk.folder_id,
                DocChunk.chunk_index,
                DocChunk.content,
                DocChunk.chunk_hash,
                DocChunk.sheet_name,
                DocChunk.heading,
                Document.filename,
            )
            .join(Document, Document.id == DocChunk.document_id)
            .where(
                DocChunk.is_deleted.is_(False),
                # 删除文档后立即从 BM25 候选中剔除（不必等 cleanup 任务完成）
                Document.is_deleted.is_(False),
            )
            .order_by(DocChunk.id.asc())
        )
        if org_id is None:
            stmt = stmt.where(
                DocChunk.user_id == user_id,
                DocChunk.org_id.is_(None),
            )
        else:
            stmt = stmt.where(DocChunk.org_id == org_id)
        if folder_id is not None:
            stmt = stmt.where(DocChunk.folder_id == folder_id)

        result = await self.db.execute(stmt)
        return [
            {
                "chunk_id": row.id,
                "document_id": row.document_id,
                "user_id": row.user_id,
                "org_id": row.org_id,
                "folder_id": row.folder_id,
                "chunk_index": row.chunk_index,
                "content": row.content,
                "chunk_hash": row.chunk_hash,
                "sheet_name": row.sheet_name,
                "heading": row.heading,
                "filename": row.filename,
            }
            for row in result.all()
        ]
