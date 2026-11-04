"""检索业务编排：LangChain 双路召回（向量 + BM25）→ RRF 融合 → 低相关兜底。

阶段 8 起检索内核换成 LangChain：
- 向量路：``KnowledgeBaseRetriever`` → ``ChromaLangChainVectorStore``（保留租户过滤与跨进程刷新）
- BM25 路：``BM25Retriever`` + 中文 ``preprocess_func``
- 融合：``EnsembleRetriever``（内部即 RRF，c=60）

service 层只负责「阈值判断 + 转成业务结构」，不直接碰 Chroma / langchain 细节。
"""
from dataclasses import dataclass, field

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.doc_chunk_repo import DocChunkRepo
from app.repo.repositories.document_repo import DocumentRepo
from app.repo.repositories.folder_repo import FolderRepo
from app.repo.db.models import Folder
from app.repo.clients.embedding import as_langchain_embeddings
from app.repo.vector.retriever import (
    KnowledgeBaseRetriever,
    _tokenize,
    build_bm25_retriever,
    build_hybrid_retriever,
)
from app.repo.vector.vector_store import ChromaLangChainVectorStore
from app.service.embedder_factory import resolve_embedder

# RRF 融合常数：score = Σ 1/(k + rank)，k 越大排名越「抹平」
# EnsembleRetriever 内部同样使用 c=60；这里只用于给 sources.score 一个近似的展示值
_RRF_K = 60

# 双路各自召回条数（融合前）
_VECTOR_TOP_K = 20
_BM25_TOP_K = 20

# 融合后真正拼入 Prompt / 返回 sources 的 chunk 条数上限
_CONTEXT_LIMIT = 6

# 低相关兜底阈值：向量路 top1 的余弦相似度低于该值，判定「知识库无充分依据」而拒答
_SIMILARITY_THRESHOLD = 0.35

# 兼容旧 import：分词函数已迁到 repo/vector/retriever.py
__all__ = [
    "RetrievalService",
    "RetrievalOutcome",
    "RetrievedChunk",
    "_tokenize",
]


@dataclass
class RetrievedChunk:
    """融合后的一条命中 chunk，字段与最终 sources 一一对应。"""

    # 对齐键：f"{document_id}:{chunk_index}"，双路召回去重靠它
    key: str
    content: str
    document_id: int
    filename: str
    chunk_index: int
    # RRF 融合分（越大越靠前）
    rrf_score: float = 0.0
    # 向量相似度（仅向量路命中时有值，1 - cosine distance）
    similarity: float | None = None


@dataclass
class RetrievalOutcome:
    """一次检索的最终结果。"""

    hits: list[RetrievedChunk] = field(default_factory=list)
    # 是否因「无结果」或「低相关」而需要拒答
    rejected: bool = False
    reject_reason: str | None = None


class RetrievalService:
    """双路召回 + RRF 融合 + 溯源编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def resolve_folder(
        self, user_id: int, folder_id: int | None
    ) -> Folder | None:
        """校验文件夹归属并返回对象；folder_id 为空或根目录返回 None。"""
        if folder_id is None:
            return None
        folder = await FolderRepo(self.db).get_by_id(user_id, folder_id)
        if folder is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="文件夹不存在"
            )
        return folder

    async def search(
        self, user_id: int, query: str, folder_id: int | None = None
    ) -> RetrievalOutcome:
        """执行双路召回并融合，返回可拼入 Prompt 的命中列表。

        :param query: 已改写 / 归一化的独立问题
        :param folder_id: 为 None 时检索全知识库，否则限定该文件夹
        """
        merged, vector_top1_similarity = await self._rank(
            user_id, query, folder_id, hybrid=True
        )

        # 低相关兜底：无结果 或 向量路 top1 相似度过低 → 拒答（上层可据此触发联网兜底）
        if not merged:
            return RetrievalOutcome(rejected=True, reject_reason="empty")
        if (
            vector_top1_similarity is not None
            and vector_top1_similarity < _SIMILARITY_THRESHOLD
        ):
            return RetrievalOutcome(rejected=True, reject_reason="low_relevance")

        return RetrievalOutcome(hits=merged[:_CONTEXT_LIMIT])

    async def rank_for_eval(
        self,
        user_id: int,
        query: str,
        folder_id: int | None = None,
        hybrid: bool = True,
        limit: int = 20,
    ) -> list[RetrievedChunk]:
        """评估用（阶段 7）：返回完整排序结果，不做低相关拒答。

        hybrid=False 时只走向量路，便于在评估脚本里对比「纯向量 vs 混合 + RRF」。
        """
        merged, _ = await self._rank(user_id, query, folder_id, hybrid=hybrid)
        return merged[:limit]

    async def _rank(
        self, user_id: int, query: str, folder_id: int | None, hybrid: bool
    ) -> tuple[list[RetrievedChunk], float | None]:
        """召回 + 融合核心，返回（排序后的命中, 向量路 top1 相似度）。"""
        lc_embeddings = as_langchain_embeddings(
            await resolve_embedder(self.db, user_id)
        )

        # 删除一致性：剔除已软删文档的命中（不等 cleanup 任务完成也立即生效）
        active_doc_ids = set(
            await DocumentRepo(self.db).list_active_ids(user_id)
        )

        vector_retriever = KnowledgeBaseRetriever(
            store=ChromaLangChainVectorStore(
                user_id=user_id,
                folder_id=folder_id,
                embedding=lc_embeddings,
            ),
            embedder=lc_embeddings,
            user_id=user_id,
            folder_id=folder_id,
            top_k=_VECTOR_TOP_K,
            active_doc_ids=active_doc_ids,
        )

        if hybrid:
            chunks = await DocChunkRepo(self.db).list_for_bm25(user_id, folder_id)
            bm25_retriever = build_bm25_retriever(chunks, k=_BM25_TOP_K)
            if bm25_retriever is None:
                documents = await vector_retriever.ainvoke(query)
            else:
                retriever = build_hybrid_retriever(
                    vector_retriever, bm25_retriever
                )
                documents = await retriever.ainvoke(query)
        else:
            documents = await vector_retriever.ainvoke(query)

        # 向量路 top1 的余弦相似度，作为低相关兜底的门槛（与融合排序无关）
        vector_top1_similarity = (
            float(vector_retriever.last_docs[0].metadata["similarity"])
            if vector_retriever.last_docs
            else None
        )

        # EnsembleRetriever 按 id_key 去重，这里再做一次保底去重
        chunk_map: dict[str, RetrievedChunk] = {}
        for rank, document in enumerate(documents):
            metadata = document.metadata
            key = (
                metadata.get("chunk_key")
                or f'{metadata.get("document_id", 0)}:{metadata.get("chunk_index", 0)}'
            )
            if key in chunk_map:
                continue
            similarity = metadata.get("similarity")
            chunk_map[key] = RetrievedChunk(
                key=key,
                content=document.page_content,
                document_id=int(metadata.get("document_id", 0)),
                filename=str(metadata.get("filename", "")),
                chunk_index=int(metadata.get("chunk_index", 0)),
                # Ensemble 不暴露原始 RRF 分；按最终排名折算一个可展示的分数
                rrf_score=1.0 / (_RRF_K + rank),
                similarity=float(similarity) if similarity is not None else None,
            )

        return list(chunk_map.values()), vector_top1_similarity
