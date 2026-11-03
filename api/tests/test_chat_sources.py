"""对话链路纯函数单元测试：追问判定、引用溯源组装、落库快照。"""
from app.service.chat_service import ChatService, _is_followup
from app.service.retrieval_service import RetrievedChunk
from app.types.chat import Source
from app.types.web import WebResult


def test_is_followup_detects_short_reference() -> None:
    assert _is_followup("那它的价格呢")


def test_is_followup_rejects_standalone_and_long() -> None:
    assert not _is_followup("你好")
    assert not _is_followup("这" * 31)


def test_build_sources_and_context_numbers_and_truncates() -> None:
    hits = [
        RetrievedChunk(
            key="1:0",
            content="内容" * 200,
            document_id=11,
            filename="a.pdf",
            chunk_index=0,
            rrf_score=0.5,
        )
    ]
    sources, context = ChatService._build_sources_and_context(hits)

    assert sources[0].index == 1
    assert sources[0].source_type == "kb"
    assert sources[0].document_id == 11
    assert sources[0].chunk_index == 0
    assert len(sources[0].excerpt) <= 201  # 200 字 + 省略号
    assert context.startswith("[1] (a.pdf #0)")


def test_build_web_sources_marks_source_type_and_url() -> None:
    results = [WebResult(title="示例标题", url="https://example.com/a", content="网页正文")]
    sources, context = ChatService._build_web_sources_and_context(results)

    assert sources[0].source_type == "web"
    assert sources[0].url == "https://example.com/a"
    assert sources[0].document_id is None
    assert sources[0].chunk_index is None
    assert "https://example.com/a" in context


def test_source_snapshot_keeps_web_fields() -> None:
    sources = [
        Source(index=1, source_type="web", filename="标题", excerpt="摘要", url="https://x")
    ]
    snapshot = ChatService._source_snapshot(sources)

    assert snapshot["1"]["source_type"] == "web"
    assert snapshot["1"]["url"] == "https://x"
    assert snapshot["1"]["document_id"] is None
