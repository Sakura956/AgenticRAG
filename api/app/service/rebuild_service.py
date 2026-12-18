"""Embedding 配置变更后的向量重建（支持个人 / 组织范围）。

不重新解析原始文件：doc_chunks 已保存 chunk 文本，直接按新 embedder 重新向量化
即可得到等价结果，也不依赖上传文件仍在磁盘上。

顺序上先算完全部新向量、再删除旧向量，保证「新模型调用失败」时旧向量仍可用；
只有新向量准备就绪后才切换，避免重建中途把知识库清空。
"""
import logging

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.doc_chunk_repo import DocChunkRepo
from app.repo.clients.embedding import as_langchain_embeddings
from app.repo.vector.vector_store import VectorStore
from app.service.embedder_factory import resolve_embedder

logger = logging.getLogger(__name__)

# 每次调用 embedding 接口的文本条数（火山方舟逐条请求，分批发避免一次性占用过多内存）
_EMBED_BATCH = 32

# 每次写入 Chroma 的条数，避免大知识库触发单次批量上限
_WRITE_BATCH = 256


class RebuildService:
    """按个人 / 组织范围重建全部知识库向量。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def rebuild_user_embeddings(self, user_id: int) -> int:
        """兼容旧调用：仅重建某用户个人范围向量。"""
        return await self.rebuild_scope_embeddings(user_id=user_id, org_id=None)

    async def rebuild_scope_embeddings(
        self, user_id: int | None = None, org_id: int | None = None
    ) -> int:
        """用当前范围的默认 embedding 配置重建全部向量，返回重建的 chunk 数。

        user_id / org_id 二选一：传 org_id 表示重建组织范围，否则用户个人范围。
        """
        if org_id is None and user_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="缺少重建范围"
            )
        # 组织范围查询不依赖具体成员，这里传 0 作为占位；个人范围必须带真实 user_id
        query_user_id = user_id if user_id is not None else 0
        chunks = await DocChunkRepo(self.db).list_for_bm25(
            query_user_id, org_id=org_id
        )
        if not chunks:
            logger.info(
                "范围 user_id=%s org_id=%s 没有可重建的 chunk，跳过向量重建",
                user_id,
                org_id,
            )
            return 0

        texts = [c["content"] for c in chunks]
        embedder = as_langchain_embeddings(
            await resolve_embedder(self.db, query_user_id, org_id=org_id)
        )

        # 1) 先完成全部 embedding（失败时不触碰旧向量）
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _EMBED_BATCH):
            vectors.extend(
                await embedder.aembed_documents(texts[start : start + _EMBED_BATCH])
            )

        if len(vectors) != len(texts):
            raise RuntimeError(
                f"embedding 返回 {len(vectors)} 条，与 chunk 数 {len(texts)} 不一致，放弃重建"
            )
        dim = len(vectors[0]) if vectors else 0
        if dim == 0:
            raise RuntimeError("embedding 返回空向量，放弃重建")

        # 2) 清空该范围旧向量（必要时整库重建以适配新维度）
        store = VectorStore()
        store.prepare_for_rebuild(query_user_id, dim, org_id=org_id)

        # 3) 写入新向量：id 与首次入库完全一致（document_id:chunk_hash），幂等可重试
        ids = [f'{c["document_id"]}:{c["chunk_hash"]}' for c in chunks]
        metadatas = [self._chroma_metadata(c, org_id) for c in chunks]
        for start in range(0, len(chunks), _WRITE_BATCH):
            end = start + _WRITE_BATCH
            store.add(
                ids=ids[start:end],
                embeddings=vectors[start:end],
                documents=texts[start:end],
                metadatas=metadatas[start:end],
            )

        logger.info(
            "范围 user_id=%s org_id=%s 向量重建完成：%s 个 chunk，维度 %s",
            user_id,
            org_id,
            len(chunks),
            dim,
        )
        return len(chunks)

    @staticmethod
    def _chroma_metadata(chunk: dict, org_id: int | None = None) -> dict:
        """按入库时的口径生成 Chroma metadata（根目录 folder_id 记为 0）。"""
        metadata = {
            "user_id": chunk.get("user_id") or 0,
            "org_id": org_id or 0,
            "folder_id": chunk.get("folder_id") or 0,
            "document_id": chunk["document_id"],
            "filename": chunk["filename"],
            "chunk_index": chunk["chunk_index"],
        }
        if chunk.get("sheet_name"):
            metadata["sheet_name"] = chunk["sheet_name"]
        if chunk.get("heading"):
            metadata["heading"] = chunk["heading"]
        return metadata
