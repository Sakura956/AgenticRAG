"""LangChain 化后的组件测试：加载器 / 切分器 / Embeddings 适配 / LangGraph 路由。

全部为纯函数或假对象测试，不依赖 MySQL / Redis / Chroma。
"""
import asyncio

from langchain_core.messages import AIMessage, AIMessageChunk

from app.repo.clients.embedding import DeterministicEmbedder, as_langchain_embeddings
from app.repo.ingest.file_loader import load_document
from app.repo.clients.llm_client import content_to_text, usage_to_dict
from app.repo.vector.retriever import KnowledgeBaseRetriever
from app.repo.ingest.text_splitter import build_chunks
from app.repo.vector.vector_store import ChromaLangChainVectorStore
from app.service.agent_graph import build_rag_graph
from app.service.prompts import REJECT_ANSWER
from app.service.retrieval_service import RetrievalOutcome, RetrievedChunk
from app.types.web import WebResult


# ---- 加载器 / 切分器 ------------------------------------------------------


def test_markdown_loader_keeps_heading_metadata(tmp_path) -> None:
    path = tmp_path / "demo.md"
    path.write_text("# 一级标题\n正文内容\n## 二级标题\n更多内容", encoding="utf-8")

    documents = asyncio.run(load_document(str(path), "md"))

    assert [d.metadata["heading"] for d in documents] == ["一级标题", "二级标题"]
    assert documents[0].page_content.startswith("# 一级标题")


def test_text_loader_returns_document(tmp_path) -> None:
    path = tmp_path / "demo.txt"
    path.write_text("纯文本内容", encoding="utf-8")

    documents = asyncio.run(load_document(str(path), "txt"))

    assert len(documents) == 1
    assert documents[0].page_content == "纯文本内容"
    assert documents[0].metadata["source"] == "demo.txt"


def test_build_chunks_returns_documents_with_sequential_index() -> None:
    documents = asyncio.run(
        _make_docs("abcdefghij" * 3, {"source": "x.txt"})
    )
    chunks = build_chunks(
        documents,
        {"user_id": 7, "document_id": 9, "filename": "x.txt"},
        chunk_size=30,
        overlap=0,
    )

    assert [c.metadata["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert all(c.metadata["document_id"] == 9 for c in chunks)
    assert all(c.metadata["source"] == "x.txt" for c in chunks)


async def _make_docs(text: str, metadata: dict):
    from langchain_core.documents import Document

    return [Document(page_content=text, metadata=metadata)]


# ---- Embeddings / LLM 适配 ------------------------------------------------


def test_embeddings_adapter_supports_sync_and_async() -> None:
    embeddings = as_langchain_embeddings(DeterministicEmbedder(dim=16))

    assert len(embeddings.embed_query("hello")) == 16
    vectors = asyncio.run(embeddings.aembed_documents(["a", "b"]))
    assert len(vectors) == 2
    assert all(len(v) == 16 for v in vectors)


def test_content_to_text_handles_content_blocks() -> None:
    assert content_to_text("普通文本") == "普通文本"
    assert content_to_text([{"type": "text", "text": "片段"}, "尾"]) == "片段尾"


def test_usage_to_dict_maps_langchain_usage_metadata() -> None:
    message = AIMessage(
        content="x",
        usage_metadata={"input_tokens": 3, "output_tokens": 5, "total_tokens": 8},
    )

    assert usage_to_dict(message) == {
        "prompt_tokens": 3,
        "completion_tokens": 5,
        "total_tokens": 8,
    }
    assert usage_to_dict(AIMessage(content="x")) is None


# ---- LangGraph 路由 -------------------------------------------------------


class _FakeChatModel:
    """只实现 bind / ainvoke 的最小 ChatModel 替身。"""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list = []

    def bind(self, **kwargs):
        return self

    async def ainvoke(self, messages):
        self.calls.append(messages)
        return AIMessage(content=self.reply)

    async def astream(self, messages):
        self.calls.append(messages)
        yield AIMessageChunk(content=self.reply)


class _FakeChatClient:
    def __init__(self, reply: str) -> None:
        self.model = _FakeChatModel(reply)

    def as_runnable(self):
        return self.model


class _FakeRetrieval:
    def __init__(self, outcome: RetrievalOutcome) -> None:
        self.outcome = outcome

    async def search(self, user_id: int, query: str, folder_id):
        return self.outcome


class _NoopRewrite:
    async def ainvoke(self, payload):
        return payload["question"]


def _invoke_graph(outcome: RetrievalOutcome, *, use_web: bool = False):
    client = _FakeChatClient("模型回答 [1]")
    graph = build_rag_graph(
        retrieval=_FakeRetrieval(outcome),
        chat_client=client,
        user_id=1,
        folder_id=None,
        use_web=use_web,
        history=[],
        rewrite_chain=_NoopRewrite(),
    )
    result = asyncio.run(
        graph.ainvoke(
            {
                "question": "问题",
                "query": "问题",
                "history": [],
                "folder_id": None,
                "use_web": use_web,
            }
        )
    )
    return result, client


def test_graph_generates_answer_with_kb_sources() -> None:
    outcome = RetrievalOutcome(
        hits=[
            RetrievedChunk(
                key="1:0",
                content="命中内容",
                document_id=1,
                filename="a.txt",
                chunk_index=0,
                rrf_score=0.5,
            )
        ]
    )

    result, client = _invoke_graph(outcome)

    assert result["answer"] == "模型回答 [1]"
    assert result["sources"][0].filename == "a.txt"
    assert len(client.model.calls) == 1


def test_graph_rejects_without_calling_llm_when_web_disabled() -> None:
    outcome = RetrievalOutcome(rejected=True, reject_reason="low_relevance")

    result, client = _invoke_graph(outcome, use_web=False)

    assert result["answer"] == REJECT_ANSWER
    assert result["sources"] == []
    assert client.model.calls == []


def test_graph_falls_back_to_web_results(monkeypatch) -> None:
    outcome = RetrievalOutcome(rejected=True, reject_reason="empty")

    class _FakeWebSearch:
        async def search(self, query: str):
            return [WebResult(title="网页", url="https://e.com", content="网页正文")]

    monkeypatch.setattr("app.service.agent_graph.WebSearchService", _FakeWebSearch)

    result, client = _invoke_graph(outcome, use_web=True)

    assert result["answer"] == "模型回答 [1]"
    assert result["sources"][0].source_type == "web"
    assert result["sources"][0].url == "https://e.com"
    assert len(client.model.calls) == 1


# ---- 向量库适配 / 租户过滤 ------------------------------------------------


class _RecordingStore:
    """记录写入参数的最小 VectorStore 替身。"""

    def __init__(self) -> None:
        self.added = None

    def add(self, ids, embeddings, documents, metadatas):
        self.added = (ids, embeddings, documents, metadatas)

    def search(self, user_id, query_embeddings, folder_id=None, top_k=20):
        return [
            {
                "content": "命中",
                "distance": 0.2,
                "metadata": {
                    "document_id": 1,
                    "chunk_index": 0,
                    "filename": "a.txt",
                    "user_id": user_id,
                },
            }
        ]


def test_vectorstore_adapter_forces_tenant_metadata() -> None:
    raw = _RecordingStore()
    store = ChromaLangChainVectorStore(store=raw, user_id=7)

    ids = store.add_texts(
        ["文本"],
        metadatas=[{"user_id": 999, "folder_id": None}],
        ids=["1:0"],
        embeddings=[[0.1, 0.2]],
    )

    assert ids == ["1:0"]
    metadata = raw.added[3][0]
    assert metadata["user_id"] == 7  # 调用方传入的 999 被覆盖
    assert metadata["folder_id"] == 0


def test_knowledge_retriever_filters_soft_deleted_documents() -> None:
    class _TwoHitStore(_RecordingStore):
        def search(self, user_id, query_embeddings, folder_id=None, top_k=20):
            return [
                {
                    "content": "有效",
                    "distance": 0.1,
                    "metadata": {
                        "document_id": 1,
                        "chunk_index": 0,
                        "filename": "a.txt",
                    },
                },
                {
                    "content": "已删除",
                    "distance": 0.2,
                    "metadata": {
                        "document_id": 2,
                        "chunk_index": 0,
                        "filename": "b.txt",
                    },
                },
            ]

    store = ChromaLangChainVectorStore(store=_TwoHitStore(), user_id=7)
    retriever = KnowledgeBaseRetriever(
        store=store,
        embedder=as_langchain_embeddings(DeterministicEmbedder(dim=4)),
        user_id=7,
        active_doc_ids={1},
    )

    documents = asyncio.run(retriever.ainvoke("查询"))

    assert [d.page_content for d in documents] == ["有效"]
    assert retriever.last_docs[0].metadata["similarity"] == 0.9
