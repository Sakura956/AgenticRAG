"""向量库访问层：封装 Chroma 的持久化客户端。

严格分层：chromadb 只允许出现在 repo/ 层。这里暴露极简的 add / count / delete 接口，
供入库管线写入、后续检索 / 删除复用。向量值由上层（embedding）计算后显式传入，
因此 collection 不配置 Chroma 自带的 embedding function。

跨进程可见性说明（重要）：
ARQ worker 负责写入向量，FastAPI 进程负责读取；两者共用同一个 Chroma 持久化目录。
Chroma 的 PersistentLocalHnswSegment 会按进程缓存已加载的 HNSW 索引，因此 API 进程
的 query() 看不到 worker 之后写入的向量（count() 会刷新，但 query() 不会），
表现为「新文档已 indexed，但检索不到，重启 API 才生效」。
这里在每次操作前检查 chroma.sqlite3 的 mtime，发现变化就重置本进程的段缓存，
让下一次查询重新从磁盘加载索引；未变化时保持缓存，避免每次查询都重建 HNSW。
"""
import asyncio
import logging
import threading
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import VectorStore as LangChainVectorStore

from app.config.settings import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# 统一 collection 名，所有租户的 chunk 向量共用一个 collection，通过 metadata 做租户过滤
_COLLECTION_NAME = "knowledge_chunks"

# 模块级惰性单例：PersistentClient 只需创建一次，避免重复实例化带来的资源开销
_client = None

# 串行化「刷新段缓存 + 使用集合」，避免并发请求在重置缓存时互相踩踏
_lock = threading.RLock()

# 上次刷新时 chroma.sqlite3 的 mtime；用于判断其他进程是否写过库
_seen_db_mtime_ns: int | None = None


def _db_mtime_ns() -> int | None:
    """返回 Chroma SQLite 元数据库的修改时间（纳秒）；文件不存在时返回 None。"""
    try:
        return (Path(settings.CHROMA_DIR) / "chroma.sqlite3").stat().st_mtime_ns
    except OSError:
        return None


def _refresh_segments_if_changed(client) -> None:
    """若其他进程改写过 Chroma，重置本进程的段缓存以重新加载 HNSW 索引。

    只依赖 Chroma 内部 LocalSegmentManager；不同版本实现若有变化则降级为
    「继续使用当前缓存」，不影响正常读写。
    """
    global _seen_db_mtime_ns
    mtime = _db_mtime_ns()
    if mtime is not None and mtime == _seen_db_mtime_ns:
        return

    try:
        from chromadb.segment.impl.manager.local import LocalSegmentManager

        client._system.instance(LocalSegmentManager).reset_state()
    except Exception:  # noqa: BLE001 - 内部实现变化时不应中断业务
        logger.warning("Chroma 段缓存刷新失败，继续使用当前缓存", exc_info=True)
    _seen_db_mtime_ns = mtime


def _get_client():
    """返回持久化客户端单例。"""
    global _client
    if _client is None:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        # 关闭匿名遥测：既避免 posthog 版本不兼容刷屏，也减少无谓的外网请求
        _client = chromadb.PersistentClient(
            path=settings.CHROMA_DIR,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
    return _client


class VectorStore:
    """Chroma 向量的写入 / 查询 / 删除封装。"""

    def __init__(self, collection: str = _COLLECTION_NAME) -> None:
        self.collection = collection

    def _get_collection(self):
        """获取（不存在则创建）集合；不含默认 embedding function。"""
        with _lock:
            client = _get_client()
            _refresh_segments_if_changed(client)
            return client.get_or_create_collection(
                name=self.collection,
                metadata={"hnsw:space": "cosine"},
            )

    def add(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict],
    ) -> None:
        """批量写入向量 + 文本 + 元数据。

        用 upsert 而非 add：ARQ 任务失败重试时，同一批 chunk 可能已写入 Chroma
        但 MySQL 事务未提交（chroma_id 未落库），重试时 add 会因主键重复报错；
        upsert 保证重复执行幂等。
        """
        self._get_collection().upsert(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )

    def count(self) -> int:
        """返回集合中向量条数（用于验收 Chroma count 是否增加）。"""
        return self._get_collection().count()

    def search(
        self,
        user_id: int,
        query_embeddings: list[list[float]],
        folder_id: int | None = None,
        top_k: int = 20,
    ) -> list[dict]:
        """向量相似度检索（阶段 4 双路召回的向量路）。

        强制按 user_id 过滤，杜绝跨租户泄露；folder_id 可选，用于把检索限定在某个文件夹内。
        返回按相似度从高到低排列的命中列表，每条含 chroma_id / distance / content / metadata。

        距离口径：collection 使用 cosine space，返回的 distance = 1 - 余弦相似度，越小越相关。
        """
        collection = self._get_collection()
        if collection.count() == 0:
            return []

        # Chroma where 过滤条件：user_id 必填，folder_id 可选。
        # 注意：Chroma 的 where 顶层只允许一个操作符，多个字段必须用 $and 组合，
        # 否则会抛 ValueError: Expected where to have exactly one operator。
        conditions: list[dict] = [{"user_id": {"$eq": user_id}}]
        if folder_id is not None:
            conditions.append({"folder_id": {"$eq": folder_id}})
        where: dict = (
            conditions[0] if len(conditions) == 1 else {"$and": conditions}
        )

        result = collection.query(
            query_embeddings=query_embeddings,
            n_results=top_k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )

        # 单条 query，取第一组结果；空集合时各字段可能缺失，统一用空列表兜底
        ids = result["ids"][0] if result.get("ids") else []
        distances = result["distances"][0] if result.get("distances") else []
        documents = result["documents"][0] if result.get("documents") else []
        metadatas = result["metadatas"][0] if result.get("metadatas") else []

        hits: list[dict] = []
        for idx, chroma_id in enumerate(ids):
            hits.append(
                {
                    "chroma_id": chroma_id,
                    "distance": distances[idx],
                    "content": documents[idx],
                    "metadata": metadatas[idx] or {},
                }
            )
        return hits

    def delete(self, ids: list[str]) -> None:
        """按 id 批量删除（阶段 6 增量删除复用）。"""
        if ids:
            self._get_collection().delete(ids=ids)

    def prepare_for_rebuild(self, user_id: int, new_dim: int) -> None:
        """清空某用户旧向量，为写入新维度向量做准备（embedding 变更后重建）。

        Chroma 的向量维度固定在 collection 上，即使删除全部记录、集合变空，
        下次写入仍会沿用旧维度。因此维度变化时只能丢弃整个 collection：
        - 维度未变：只删该用户向量，其他租户不受影响；
        - 维度变化且该用户独占整个 collection：整库重建；
        - 维度变化且还有其他租户数据：无法只重建单个用户，抛错交由上层记录。
        """
        with _lock:
            collection = self._get_collection()
            total = collection.count()

            if total == 0:
                # 空集合也可能残留旧维度，直接丢弃保证新维度可写入
                self._reset_collection_locked(_get_client())
                return

            user_count = len(
                collection.get(
                    where={"user_id": {"$eq": user_id}}, include=[]
                ).get("ids", [])
            )
            embeddings = collection.get(
                limit=1, include=["embeddings"]
            ).get("embeddings")
            existing_dim = (
                len(embeddings[0])
                if embeddings is not None and len(embeddings) > 0
                else None
            )

            if existing_dim is not None and existing_dim != new_dim:
                if user_count == total:
                    self._reset_collection_locked(_get_client())
                    return
                raise RuntimeError(
                    f"新 embedding 维度 {new_dim} 与现有向量维度 {existing_dim} 不一致，"
                    "且向量库中还有其他用户的数据，无法只重建当前用户；"
                    "请清空 api/chroma 后对所有知识库重新入库"
                )

            collection.delete(where={"user_id": {"$eq": user_id}})

    def _reset_collection_locked(self, client) -> None:
        """删除整个 collection（调用方需已持有 _lock）。"""
        global _seen_db_mtime_ns
        try:
            client.delete_collection(self.collection)
        except Exception:  # noqa: BLE001 - collection 不存在时忽略
            logger.warning("重建向量库时删除 collection 失败", exc_info=True)
        # 下次访问时重新 get_or_create；清空 mtime 缓存，避免误用旧段缓存
        _seen_db_mtime_ns = None


class ChromaLangChainVectorStore(LangChainVectorStore):
    """把 ``VectorStore`` 适配成 LangChain ``VectorStore`` 接口。

    为什么不直接用 ``langchain_chroma.Chroma``：
    1. 它会自建 PersistentClient，绕过 ``_refresh_segments_if_changed``，
       导致 worker 新写入的向量在本进程检索不到（必须重启 API）；
    2. 本项目所有查询都强制带 ``user_id`` 过滤，租户上下文需要在实例上绑定。

    因此这里保留现有 Chroma 访问实现，只做接口适配。租户信息通过构造参数
    绑定，绝不放进可被 LLM 影响的元数据。
    """

    def __init__(
        self,
        store: VectorStore | None = None,
        user_id: int = 0,
        folder_id: int | None = None,
        embedding: Embeddings | None = None,
    ) -> None:
        self._store = store or VectorStore()
        self._user_id = user_id
        self._folder_id = folder_id
        self._embedding = embedding

    @classmethod
    def from_texts(
        cls,
        texts: list[str],
        embedding: Embeddings,
        metadatas: list[dict] | None = None,
        *,
        user_id: int,
        folder_id: int | None = None,
        ids: list[str] | None = None,
        **kwargs,
    ) -> "ChromaLangChainVectorStore":
        """LangChain 抽象方法要求；租户必须显式传入。"""
        instance = cls(embedding=embedding, user_id=user_id, folder_id=folder_id)
        instance.add_texts(texts, metadatas=metadatas, ids=ids, **kwargs)
        return instance

    def add_texts(
        self,
        texts,
        metadatas: list[dict] | None = None,
        *,
        ids: list[str] | None = None,
        **kwargs,
    ) -> list[str]:
        """写入文本：向量由 embedding 计算，id 缺省时按内容哈希生成。"""
        text_list = list(texts)
        embeddings = kwargs.get("embeddings")
        if embeddings is None:
            if self._embedding is None:
                raise ValueError("add_texts 需要 embedding 或显式传入 embeddings")
            embeddings = self._embedding.embed_documents(text_list)

        if ids is None:
            import hashlib

            ids = [hashlib.sha256(t.encode("utf-8")).hexdigest() for t in text_list]
        if metadatas is None:
            metadatas = [{} for _ in text_list]

        # Chroma metadata 只接受原始类型；folder_id 为空统一记为 0（与入库管线一致）
        normalized: list[dict] = []
        for metadata in metadatas:
            item = dict(metadata)
            # 租户由实例绑定，覆盖调用方传入的同名字段，杜绝跨租户写入
            item["user_id"] = self._user_id
            item["folder_id"] = item.get("folder_id") or self._folder_id or 0
            normalized.append(item)

        self._store.add(
            ids=ids,
            embeddings=embeddings,
            documents=text_list,
            metadatas=normalized,
        )
        return ids

    def similarity_search(self, query: str, k: int = 4, **kwargs):
        """LangChain 抽象方法要求；同步路径仅用于非 async 调用方。"""
        if self._embedding is None:
            raise ValueError("similarity_search 需要 embedding")
        return self.similarity_search_by_vector(
            self._embedding.embed_query(query), k=k, **kwargs
        )

    def similarity_search_by_vector(self, embedding: list[float], k: int = 4, **kwargs):
        """按查询向量检索，返回 Document 列表（不暴露分数）。"""
        return [
            doc
            for doc, _ in self.similarity_search_with_relevance_by_vector(
                embedding, k=k
            )
        ]

    def similarity_search_with_relevance_by_vector(
        self, embedding: list[float], k: int = 4
    ) -> list[tuple[Document, float]]:
        """按查询向量检索，返回 ``(Document, 余弦相似度)``，越大越相关。"""
        hits = self._store.search(
            user_id=self._user_id,
            query_embeddings=[embedding],
            folder_id=self._folder_id,
            top_k=k,
        )
        results: list[tuple[Document, float]] = []
        for hit in hits:
            metadata = dict(hit["metadata"])
            metadata["chunk_key"] = (
                f'{metadata.get("document_id")}:{metadata.get("chunk_index")}'
            )
            similarity = 1.0 - float(hit["distance"])
            metadata["similarity"] = similarity
            results.append(
                (Document(page_content=hit["content"], metadata=metadata), similarity)
            )
        return results

    async def asimilarity_search_with_relevance_by_vector(
        self, embedding: list[float], k: int = 4
    ) -> list[tuple[Document, float]]:
        """异步版本：Chroma 查询是同步阻塞调用，放到线程池执行。"""
        return await asyncio.to_thread(
            self.similarity_search_with_relevance_by_vector, embedding, k
        )