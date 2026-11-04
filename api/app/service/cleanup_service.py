"""清理业务：删除文档的 Chroma 向量与 MySQL 切片记录（阶段 6，供 ARQ 任务调用）。"""
import logging
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.doc_chunk_repo import DocChunkRepo
from app.repo.repositories.doc_index_repo import DocIndexRepo
from app.repo.repositories.document_repo import DocumentRepo
from app.repo.vector.vector_store import VectorStore

logger = logging.getLogger(__name__)


class CleanupService:
    """按 document_id 清理向量与切片（幂等，可安全重试）。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def cleanup_document(self, document_id: int) -> None:
        """删除某文档的全部向量，并软删 doc_index_records / doc_chunks。

        以 document_id 为唯一清理范围，避免误删其他文档（含同名新上传的文档）。
        """
        chroma_ids = await DocIndexRepo(self.db).list_chroma_ids(document_id)
        # 先取出物理文件路径（软删后记录仍在，这里提前读取避免额外查询）
        doc = await DocumentRepo(self.db).get_any(document_id)

        # 先删 Chroma 向量（幂等：空列表直接跳过）
        if chroma_ids:
            VectorStore().delete(chroma_ids)

        # 再软删 MySQL 侧记录
        await DocIndexRepo(self.db).soft_delete_by_document(document_id)
        await DocChunkRepo(self.db).soft_delete_by_document(document_id)
        await self.db.commit()

        # 最后删除落盘文件：删除/同名重传后旧文件不再需要，避免 storage 无限增长。
        # 删除失败只记日志（幂等重试会再次尝试），不影响向量与元数据清理。
        if doc is not None and doc.storage_path:
            try:
                Path(doc.storage_path).unlink(missing_ok=True)
            except OSError:
                logger.warning(
                    "物理文件删除失败 document_id=%s path=%s",
                    document_id,
                    doc.storage_path,
                    exc_info=True,
                )

        logger.info(
            "已清理文档 document_id=%s，删除向量 %s 条", document_id, len(chroma_ids)
        )
