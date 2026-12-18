"""入库管线业务编排：解析 → 切分 → embedding → 双写（Chroma + doc_chunks）→ 状态更新。

此服务同时供 ARQ worker 调用（worker 进程自己建会话），也是阶段 4 检索前的完整入库逻辑。
"""
import hashlib
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.doc_chunk_repo import DocChunkRepo
from app.repo.repositories.doc_index_repo import DocIndexRepo
from app.repo.repositories.document_repo import DocumentRepo
from app.repo.clients.embedding import as_langchain_embeddings
from app.repo.ingest.file_loader import load_document
from app.repo.db.models import DocChunk, DocIndexRecord
from app.repo.ingest.text_splitter import build_chunks
from app.repo.vector.vector_store import ChromaLangChainVectorStore
from app.service.embedder_factory import resolve_embedder
from app.types.document import DocumentStatus

logger = logging.getLogger(__name__)


def _chunk_hash(text: str) -> str:
    """计算单个 chunk 的 SHA-256（幂等去重依据）。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class IndexService:
    """文档入库的业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def run(self, document_id: int) -> None:
        """对单个文档执行完整入库管线（幂等：已 indexed 直接返回）。"""
        doc_repo = DocumentRepo(self.db)
        doc = await doc_repo.get_any(document_id)
        if doc is None:
            logger.warning("入库任务收到不存在的文档 id=%s", document_id)
            return
        if doc.parse_status == DocumentStatus.INDEXED.value:
            return

        # 标记处理中
        await doc_repo.set_status(doc, DocumentStatus.PROCESSING)
        await self.db.commit()

        try:
            # 1) 解析（LangChain BaseLoader → list[Document]）
            documents = await load_document(doc.storage_path, doc.file_ext)

            # 2) 切分（每个 chunk 附带 user_id / folder_id / document_id / filename / chunk_index）
            base_metadata = {
                "user_id": doc.user_id,
                "org_id": doc.org_id,
                "folder_id": doc.folder_id,
                "document_id": doc.id,
                "filename": doc.filename,
            }
            chunks = build_chunks(documents, base_metadata)

            # 3) chunk 级幂等：已入库的 chunk 跳过 embedding 与 doc_chunks 写入
            existing = await DocIndexRepo(self.db).existing_hashes(doc.id)
            new_items: list[tuple] = []
            for chunk in chunks:
                h = _chunk_hash(chunk.page_content)
                if h not in existing:
                    new_items.append((chunk, h))

            # 3.5) 删除竞态保护：若文档在解析期间已被软删，直接放弃入库，
            #      避免「先删除后入库」导致向量残留（检索侧虽已过滤，但会留垃圾数据）
            await self.db.refresh(doc)
            if doc.is_deleted:
                logger.info("文档 id=%s 已被删除，跳过入库", doc.id)
                return

            # 4) embedding + 双写（仅处理新 chunk）
            if new_items:
                # LangChain Embeddings / VectorStore 抽象贯穿入库管线
                embeddings = as_langchain_embeddings(
                    await resolve_embedder(self.db, doc.user_id, org_id=doc.org_id)
                )
                texts = [chunk.page_content for chunk, _ in new_items]
                vectors = await embeddings.aembed_documents(texts)

                chroma_ids = [f"{doc.id}:{h}" for _, h in new_items]
                ChromaLangChainVectorStore(
                    user_id=doc.user_id,
                    folder_id=doc.folder_id,
                    org_id=doc.org_id,
                    embedding=embeddings,
                ).add_texts(
                    texts,
                    metadatas=[
                        self._chroma_metadata(chunk) for chunk, _ in new_items
                    ],
                    ids=chroma_ids,
                    embeddings=vectors,
                )

                # MySQL 双写：doc_chunks（BM25 / 溯源）+ doc_index_records（幂等 + chroma_id 回填）
                chunk_models = [
                    DocChunk(
                        document_id=doc.id,
                        user_id=doc.user_id,
                        org_id=doc.org_id,
                        folder_id=doc.folder_id,
                        chunk_index=chunk.metadata["chunk_index"],
                        content=chunk.page_content,
                        chunk_hash=h,
                        sheet_name=chunk.metadata.get("sheet_name"),
                        heading=chunk.metadata.get("heading"),
                    )
                    for chunk, h in new_items
                ]
                record_models = [
                    DocIndexRecord(document_id=doc.id, chunk_hash=h, chroma_id=cid)
                    for cid, (_, h) in zip(chroma_ids, new_items)
                ]
                await DocChunkRepo(self.db).add_many(chunk_models)
                await DocIndexRepo(self.db).add_many(record_models)

            # 5) 提交并回填最终状态
            await self.db.commit()
            chunk_count = await DocChunkRepo(self.db).count_by_document(doc.id)
            await doc_repo.set_status(
                doc, DocumentStatus.INDEXED, chunk_count=chunk_count
            )
            await self.db.commit()
            logger.info("文档 id=%s 入库完成，共 %s 个 chunk", doc.id, chunk_count)

        except Exception as exc:  # noqa: BLE001 - 入库失败统一标记 failed 后重抛
            await self.db.rollback()
            # 回滚后重查，避免对象已过期
            failed_doc = await doc_repo.get_any(document_id)
            if failed_doc is not None:
                await doc_repo.set_status(failed_doc, DocumentStatus.FAILED)
                await self.db.commit()
            logger.exception("文档 id=%s 入库失败", document_id)
            raise exc

    @staticmethod
    def _chroma_metadata(chunk) -> dict:
        """把 chunk 元数据收敛为 Chroma 允许的原始类型（None → 根目录 0）。"""
        metadata = {
            # user_id / org_id / folder_id 是检索时 Chroma where 过滤的依据
            "user_id": chunk.metadata["user_id"],
            # 个人文档 org_id 为空统一记为 0
            "org_id": chunk.metadata.get("org_id") or 0,
            "folder_id": chunk.metadata.get("folder_id") or 0,
            "document_id": chunk.metadata["document_id"],
            "filename": chunk.metadata["filename"],
            "chunk_index": chunk.metadata["chunk_index"],
        }
        if chunk.metadata.get("sheet_name"):
            metadata["sheet_name"] = chunk.metadata["sheet_name"]
        if chunk.metadata.get("heading"):
            metadata["heading"] = chunk.metadata["heading"]
        return metadata