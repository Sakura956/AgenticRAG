"""检索业务编排：按范围执行 LangChain 双路召回（向量 + BM25）→ RRF 融合 → 低相关兜底。

支持个人范围、组织范围，以及「个人 + 组织」混合范围：
- 每个范围用各自的 embedder（个人默认 / 组织默认）生成查询向量并分别召回；
- 范围内向量 + BM25 经 EnsembleRetriever 融合；
- 多范围结果再按 chunk_key 做跨范围 RRF 合并；
- 所有范围的向量 top1 都低于阈值（或无结果）才拒答。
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
from app.types.scope import KnowledgeScope

# RRF 融合常数：score = Σ 1/(k + rank)，k 越大排名越「抹平」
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
    "get_retrieval_threshold",
    "RetrievalService",
    "RetrievalOutcome",
    "RetrievedChunk",
    "_tokenize",
]


def get_retrieval_threshold() -> float:
    """返回低相关拒答阈值（供测试 / 评估脚本引用）。"""
    return _SIMILARITY_THRESHOLD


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
    # 来源范围：personal / org
    scope: str = "personal"
    # 来源所属组织 id（个人来源为空）
    org_id: int | None = None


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
        self,
        user_id: int,
        folder_id: int | None,
        scopes: list[KnowledgeScope] | None = None,
    ) -> Folder | None:
        """校验文件夹属于允许的范围并返回对象；folder_id 为空返回 None。"""
        if folder_id is None:
            return None
        allowed_scopes = scopes or [KnowledgeScope.personal(user_id)]
        for scope in allowed_scopes:
            folder = await FolderRepo(self.db).get_in_scope(
                user_id, folder_id, scope.org_id
            )
            if folder is not None:
                return folder
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="文件夹不存在"
        )

    async def search(
        self,
        user_id: int,
        query: str,
        folder_id: int | None = None,
        scopes: list[KnowledgeScope] | None = None,
    ) -> RetrievalOutcome:
        """执行范围化双路召回并融合，返回可拼入 Prompt 的命中列表。"""
        allowed_scopes = scopes or [KnowledgeScope.personal(user_id)]
        merged, similarities = await self._rank(
            user_id, query, folder_id, allowed_scopes, hybrid=True
        )

        if not merged:
            return RetrievalOutcome(rejected=True, reject_reason="empty")
        valid_similarities = [s for s in similarities if s is not None]
        if not valid_similarities or max(valid_similarities) < _SIMILARITY_THRESHOLD:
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
        """评估用：返回个人范围完整排序结果，不做低相关拒答。"""
        merged, _ = await self._rank(
            user_id,
            query,
            folder_id,
            [KnowledgeScope.personal(user_id)],
            hybrid=hybrid,
        )
        return merged[:limit]

    async def _rank(
        self,
        user_id: int,
        query: str,
        folder_id: int | None,
        scopes: list[KnowledgeScope],
        hybrid: bool,
    ) -> tuple[list[RetrievedChunk], list[float | None]]:
        """召回 + 融合核心，返回（排序后的命中, 各范围向量 top1 相似度）。"""
        doc_repo = DocumentRepo(self.db)
        folder_repo = FolderRepo(self.db)
        chunk_repo = DocChunkRepo(self.db)

        scoped_results: list[list[RetrievedChunk]] = []
        similarities: list[float | None] = []

        for scope in scopes:
            org_id = scope.org_id
            # 指定了 folder_id 时，只检索确实属于该范围的那个文件夹
            if folder_id is not None:
                folder = await folder_repo.get_in_scope(user_id, folder_id, org_id)
                if folder is None:
                    continue

            lc_embeddings = as_langchain_embeddings(
                await resolve_embedder(self.db, user_id, org_id=org_id)
            )
            # 删除一致性：剔除已软删文档的命中
            active_doc_ids = set(
                await doc_repo.list_active_ids(user_id, org_id=org_id)
            )
            vector_retriever = KnowledgeBaseRetriever(
                store=ChromaLangChainVectorStore(
                    user_id=user_id,
                    org_id=org_id,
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
                chunks = await chunk_repo.list_for_bm25(
                    user_id, folder_id, org_id=org_id
                )
                bm25_retriever = build_bm25_retriever(chunks, k=_BM25_TOP_K)
                if bm25_retriever is None:
                    documents = await vector_retriever.ainvoke(query)
                else:
                    retriever = build_hybrid_retriever(vector_retriever, bm25_retriever)
                    documents = await retriever.ainvoke(query)
            else:
                documents = await vector_retriever.ainvoke(query)

            vector_top1_similarity = (
                float(vector_retriever.last_docs[0].metadata["similarity"])
                if vector_retriever.last_docs
                else None
            )
            similarities.append(vector_top1_similarity)

            scope_chunks: list[RetrievedChunk] = []
            seen_keys: set[str] = set()
            for rank, document in enumerate(documents):
                metadata = document.metadata
                key = (
                    metadata.get("chunk_key")
                    or f'{metadata.get("document_id", 0)}:{metadata.get("chunk_index", 0)}'
                )
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                similarity = metadata.get("similarity")
                scope_chunks.append(
                    RetrievedChunk(
                        key=key,
                        content=document.page_content,
                        document_id=int(metadata.get("document_id", 0)),
                        filename=str(metadata.get("filename", "")),
                        chunk_index=int(metadata.get("chunk_index", 0)),
                        rrf_score=1.0 / (_RRF_K + rank),
                        similarity=float(similarity) if similarity is not None else None,
                        scope="org" if org_id is not None else "personal",
                        org_id=org_id,
                    )
                )
            scoped_results.append(scope_chunks)

        return self._merge_scopes(scoped_results), similarities

    @staticmethod
    def _merge_scopes(
        scoped_results: list[list[RetrievedChunk]]
    ) -> list[RetrievedChunk]:
        """跨范围 RRF 合并：同一 chunk 累加分值，按总分降序返回。"""
        chunk_map: dict[str, RetrievedChunk] = {}
        scores: dict[str, float] = {}
        for scope_chunks in scoped_results:
            for rank, chunk in enumerate(scope_chunks):
                if chunk.key not in chunk_map:
                    chunk_map[chunk.key] = chunk
                    scores[chunk.key] = 0.0
                scores[chunk.key] += 1.0 / (_RRF_K + rank)
        for key, chunk in chunk_map.items():
            chunk.rrf_score = scores[key]
        return sorted(chunk_map.values(), key=lambda c: c.rrf_score, reverse=True)
