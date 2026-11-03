"""检索业务编排：双路召回（向量 + BM25）→ RRF 融合 → 低相关兜底 → 引用溯源。

阶段 4 的核心检索管线，供 chat_service 在 use_kb=True 时调用。严格分层：
- 只 import repo（chromadb / sqlalchemy / rank_bm25 等数据与算法访问都收在 repo 层或本层）；
- 返回给 chat_service 的是结构化的 RetrievedChunk 列表，不传裸 dict / ORM 对象。
"""
import re
from dataclasses import dataclass, field

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.doc_chunk_repo import DocChunkRepo
from app.repo.document_repo import DocumentRepo
from app.repo.folder_repo import FolderRepo
from app.repo.models import Folder
from app.repo.vector_store import VectorStore
from app.service.embedder_factory import resolve_embedder

# RRF 融合常数：score = Σ 1/(k + rank)，k 越大排名越「抹平」
_RRF_K = 60

# 双路各自召回条数（融合前）
_VECTOR_TOP_K = 20
_BM25_TOP_K = 20

# 融合后真正拼入 Prompt / 返回 sources 的 chunk 条数上限
_CONTEXT_LIMIT = 6

# 低相关兜底阈值：向量路 top1 的余弦相似度低于该值，判定「知识库无充分依据」而拒答
_SIMILARITY_THRESHOLD = 0.35

# 匹配「英文/数字连续串」或「单个中文字符」
_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]")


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


def _tokenize(text: str) -> list[str]:
    """中文友好的分词：中文按「单字 + 相邻两字 bigram」切，英文/数字按词切。

    单字保证短查询能命中；bigram 捕捉词义；虚词（「的/了/是」）因在语料中高频、
    idf 低而自动被压低权重，无需手工维护停用词表。
    """
    parts = _TOKEN_RE.findall(text)
    cjk_buffer: list[str] = []
    tokens: list[str] = []

    def flush() -> None:
        """把累积的中文字符序列展开为单字 + bigram。"""
        for single in cjk_buffer:
            tokens.append(single)
        for i in range(len(cjk_buffer) - 1):
            tokens.append(cjk_buffer[i] + cjk_buffer[i + 1])

    for part in parts:
        if re.fullmatch(r"[a-zA-Z0-9]+", part):
            flush()
            cjk_buffer = []
            tokens.append(part.lower())
        else:
            cjk_buffer.append(part)
    flush()
    return tokens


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
        # 0) 查询向量化
        embedder = await resolve_embedder(self.db, user_id)
        query_vec = (await embedder.embed_texts([query]))[0]

        # 1) 向量路：Chroma similarity search（强制 user_id 过滤）
        vector_hits = VectorStore().search(
            user_id=user_id,
            query_embeddings=[query_vec],
            folder_id=folder_id,
            top_k=_VECTOR_TOP_K,
        )
        # 1.5) 删除一致性：剔除已软删文档的命中（不等 cleanup 任务完成也立即生效）
        active_doc_ids = await DocumentRepo(self.db).list_active_ids(user_id)
        vector_hits = [
            hit
            for hit in vector_hits
            if int(hit["metadata"].get("document_id", 0)) in active_doc_ids
        ]
        # 向量路 top1 的余弦相似度，作为低相关兜底的门槛（与 RRF 融合结果无关）
        vector_top1_similarity = (
            1.0 - float(vector_hits[0]["distance"]) if vector_hits else None
        )

        # 2) RRF 融合（按 rank，天然规避两路量级差异）
        rrf_scores: dict[str, float] = {}
        chunk_map: dict[str, RetrievedChunk] = {}

        for rank, hit in enumerate(vector_hits):
            key = _vector_key(hit["metadata"])
            similarity = 1.0 - float(hit["distance"])
            rrf_scores[key] = rrf_scores.get(key, 0.0) + 1.0 / (_RRF_K + rank)
            chunk_map[key] = RetrievedChunk(
                key=key,
                content=hit["content"],
                document_id=int(hit["metadata"].get("document_id", 0)),
                filename=str(hit["metadata"].get("filename", "")),
                chunk_index=int(hit["metadata"].get("chunk_index", 0)),
                similarity=similarity,
            )

        # BM25 路：纯向量评估模式跳过，避免无谓的 SQL + 建索引开销
        if hybrid:
            bm25_hits = await self._bm25_search(user_id, query, folder_id)
            for rank, hit in enumerate(bm25_hits):
                key = _bm25_key(hit)
                rrf_scores[key] = rrf_scores.get(key, 0.0) + 1.0 / (_RRF_K + rank)
                if key not in chunk_map:
                    chunk_map[key] = RetrievedChunk(
                        key=key,
                        content=hit["content"],
                        document_id=hit["document_id"],
                        filename=hit["filename"],
                        chunk_index=hit["chunk_index"],
                    )

        # 按 RRF 分降序
        ordered = sorted(chunk_map.items(), key=lambda kv: rrf_scores[kv[0]], reverse=True)
        merged: list[RetrievedChunk] = []
        for key, _ in ordered:
            chunk = chunk_map[key]
            chunk.rrf_score = rrf_scores[key]
            merged.append(chunk)

        return merged, vector_top1_similarity

    async def _bm25_search(
        self, user_id: int, query: str, folder_id: int | None
    ) -> list[dict]:
        """BM25 路召回：加载 chunk → 建索引 → 打分 → 返回 Top-K。"""
        chunks = await DocChunkRepo(self.db).list_for_bm25(user_id, folder_id)
        if not chunks:
            return []

        from rank_bm25 import BM25Okapi

        corpus = [_tokenize(c["content"]) for c in chunks]
        bm25 = BM25Okapi(corpus)
        scores = bm25.get_scores(_tokenize(query))

        # 按分数降序取前 K（分数 <= 0 视为未命中）
        indexed = [
            (i, chunks[i], scores[i])
            for i in range(len(chunks))
            if scores[i] > 0
        ]
        indexed.sort(key=lambda item: item[2], reverse=True)
        return [
            {
                "content": chunk["content"],
                "document_id": chunk["document_id"],
                "filename": chunk["filename"],
                "chunk_index": chunk["chunk_index"],
            }
            for _, chunk, _ in indexed[:_BM25_TOP_K]
        ]


def _vector_key(metadata: dict) -> str:
    """向量路命中的对齐键。"""
    return f'{metadata.get("document_id")}:{metadata.get("chunk_index")}'


def _bm25_key(hit: dict) -> str:
    """BM25 路命中的对齐键。"""
    return f'{hit["document_id"]}:{hit["chunk_index"]}'