"""入库记录数据访问层：只负责 doc_index_records 表的读写（chunk 级幂等）。"""
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import DocIndexRecord


class DocIndexRepo:
    """doc_index_records 的查询与写入，承载 chunk 级幂等去重。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def existing_hashes(self, document_id: int) -> set[str]:
        """返回某文档已入库的 chunk_hash 集合，用于跳过重复 chunk。"""
        stmt = select(DocIndexRecord.chunk_hash).where(
            DocIndexRecord.document_id == document_id,
            DocIndexRecord.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return set(result.scalars().all())

    async def add_many(self, records: list[DocIndexRecord]) -> None:
        """批量写入入库记录（flush 以便与 doc_chunks 同事务）。"""
        self.db.add_all(records)
        await self.db.flush()

    async def list_chroma_ids(self, document_id: int) -> list[str]:
        """返回某文档已入库记录中的 chroma_id 列表（阶段 6 删除向量用）。"""
        stmt = select(DocIndexRecord.chroma_id).where(
            DocIndexRecord.document_id == document_id,
            DocIndexRecord.is_deleted.is_(False),
            DocIndexRecord.chroma_id.is_not(None),
        )
        result = await self.db.execute(stmt)
        return [cid for cid in result.scalars().all() if cid]

    async def soft_delete_by_document(self, document_id: int) -> None:
        """软删除某文档的全部入库记录（阶段 6 清理）。"""
        stmt = (
            update(DocIndexRecord)
            .where(
                DocIndexRecord.document_id == document_id,
                DocIndexRecord.is_deleted.is_(False),
            )
            .values(is_deleted=True)
        )
        await self.db.execute(stmt)