"""文本切分器单元测试（阶段 2 / 阶段 7 回归）。"""
from dataclasses import dataclass

from app.repo.ingest.text_splitter import build_chunks, split_text


@dataclass
class _Block:
    """模拟 file_loader 的 LoadedBlock（只需 text + metadata）。"""

    text: str
    metadata: dict


def test_split_empty_and_whitespace() -> None:
    assert split_text("") == []
    assert split_text("   \n\t ") == []


def test_split_short_text_kept_whole() -> None:
    assert split_text("短文本内容", chunk_size=100, overlap=10) == ["短文本内容"]


def test_split_respects_chunk_size_and_overlap() -> None:
    # 无换行 → 硬切；每块不超过 chunk_size，相邻块按 overlap 重叠
    text = "abcdefghij" * 10  # 100 字符
    chunks = split_text(text, chunk_size=30, overlap=10)

    assert all(len(c) <= 30 for c in chunks)
    assert chunks[0] == text[:30]
    assert chunks[1].startswith(text[20:30])
    assert chunks[-1].endswith(text[-1])


def test_split_prefers_newline_boundary() -> None:
    # 换行是切分边界，不能把整行从中间截断。
    # 注意：RecursiveCharacterTextSplitter 默认 strip_whitespace=True，
    # 边界换行会被去掉，因此这里按 strip 后的内容断言。
    text = "a" * 25 + "\n" + "b" * 25
    chunks = split_text(text, chunk_size=30, overlap=0)
    assert chunks[0].strip() == "a" * 25


def test_split_zero_overlap_is_not_overridden() -> None:
    # 回归：overlap=0 曾被 `or` 回退成默认重叠，导致切分原地打转
    text = "a" * 25 + "\n" + "b" * 25
    chunks = split_text(text, chunk_size=30, overlap=0)
    assert [c.strip() for c in chunks] == ["a" * 25, "b" * 25]


def test_split_rejects_invalid_overlap() -> None:
    import pytest

    with pytest.raises(ValueError):
        split_text("abc", chunk_size=30, overlap=30)


def test_build_chunks_indexes_sequentially_and_merges_metadata() -> None:
    blocks = [
        _Block(text="abcdefghij" * 3, metadata={"page": 1}),
        _Block(text="xyz", metadata={"page": 2}),
    ]
    chunks = build_chunks(
        blocks,
        {"user_id": 7, "document_id": 9, "filename": "demo.txt"},
        chunk_size=30,
        overlap=0,
    )

    assert [c.metadata["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert all(c.metadata["document_id"] == 9 for c in chunks)
    # 块级 metadata 覆盖基础 metadata
    assert chunks[0].metadata["page"] == 1
    assert chunks[-1].metadata["page"] == 2
