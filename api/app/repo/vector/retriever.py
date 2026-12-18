"""LangChain Retriever 封装：向量路 + BM25 路 + EnsembleRetriever(RRF)。

- 向量路：``KnowledgeBaseRetriever`` 包住 ``ChromaLangChainVectorStore``，
  强制注入 user_id / folder_id，并在查询后剔除已软删文档；
- BM25 路：``BM25Retriever`` 必须传中文友好的 ``preprocess_func``；
- 融合：``EnsembleRetriever`` 内部就是 RRF（默认 c=60）。

``EnsembleRetriever`` 不暴露每一路的原始分数，因此向量路把 top1 相似度
记录在 ``last_docs`` 上，供上层做「低相关拒答」判断。
"""
import re
from typing import Any

from langchain_classic.retrievers import EnsembleRetriever
from langchain_community.retrievers import BM25Retriever
from langchain_core.callbacks import AsyncCallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict, PrivateAttr

from app.repo.vector.vector_store import ChromaLangChainVectorStore

# 匹配「英文/数字连续串」或「单个中文字符」
_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+|[一-鿿]")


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


class KnowledgeBaseRetriever(BaseRetriever):
    """向量路 Retriever：租户上下文在构造时绑定，不暴露给模型。"""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    store: ChromaLangChainVectorStore
    embedder: Any
    user_id: int
    folder_id: int | None = None
    top_k: int = 20
    # 已软删文档的 id 集合；None 表示不过滤（仅评估脚本等内部场景使用）
    active_doc_ids: set[int] | None = None

    # 最近一次检索结果（按相似度降序），供上层读取 top1 相似度
    _last_docs: list[Document] = PrivateAttr(default_factory=list)

    @property
    def last_docs(self) -> list[Document]:
        """最近一次检索引擎返回的 Document（含 similarity 元数据）。"""
        return self._last_docs

    def _get_relevant_documents(
        self, query: str, *, run_manager
    ) -> list[Document]:
        """同步调用不做支持：避免在事件循环里阻塞。"""
        raise RuntimeError("KnowledgeBaseRetriever 仅支持 async 调用")

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: AsyncCallbackManagerForRetrieverRun
    ) -> list[Document]:
        """向量化查询 → Chroma 检索 → 过滤已删除文档 → 转 Document。"""
        vector = await self.embedder.aembed_query(query)
        scored = await self.store.asimilarity_search_with_relevance_by_vector(
            vector, k=self.top_k
        )

        documents: list[Document] = []
        for document, similarity in scored:
            document_id = int(document.metadata.get("document_id", 0))
            if self.active_doc_ids is not None and document_id not in self.active_doc_ids:
                continue
            # EnsembleRetriever 会保留 metadata，融合后仍可取到相似度
            document.metadata["similarity"] = similarity
            documents.append(document)

        self._last_docs = documents
        return documents


def build_bm25_retriever(
    chunks: list[dict], k: int = 20
) -> BM25Retriever | None:
    """用 doc_chunks 建 BM25 索引；无切片的用户返回 None。"""
    if not chunks:
        return None

    documents = [
        Document(
            page_content=chunk["content"],
            metadata={
                "chunk_key": f'{chunk["document_id"]}:{chunk["chunk_index"]}',
                "document_id": chunk["document_id"],
                "folder_id": chunk.get("folder_id"),
                "org_id": chunk.get("org_id") or 0,
                "chunk_index": chunk["chunk_index"],
                "filename": chunk["filename"],
                "sheet_name": chunk.get("sheet_name"),
                "heading": chunk.get("heading"),
            },
        )
        for chunk in chunks
    ]
    return BM25Retriever.from_documents(
        documents, k=k, preprocess_func=_tokenize
    )


def build_hybrid_retriever(
    vector_retriever: KnowledgeBaseRetriever,
    bm25_retriever: BM25Retriever,
    weights: list[float] | None = None,
) -> EnsembleRetriever:
    """组合双路召回；``id_key`` 让去重按 (document_id, chunk_index) 对齐。"""
    return EnsembleRetriever(
        retrievers=[vector_retriever, bm25_retriever],
        weights=weights or [0.5, 0.5],
        id_key="chunk_key",
    )
