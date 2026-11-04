"""文本切分器：基于 LangChain ``RecursiveCharacterTextSplitter``。

中文场景的关键是自定义 ``separators``：默认的 ``["\\n\\n", "\\n", " ", ""]``
在中文里几乎没有空格可用，会退化成按字符硬切。这里补上中文标点，
让切点优先落在句子边界上。

输入 / 输出统一使用 LangChain ``Document``，元数据随 document 向下游传递。
"""
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config.settings import get_settings

settings = get_settings()

# 优先段落 → 换行 → 中英文句末标点 → 逗号 → 空格；最后才按字符硬切
_SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", "!", "?", ";", "，", ",", " ", ""]

# 兼容旧调用方（file_loader 曾返回 LoadedBlock）
Chunk = Document


def _build_splitter(chunk_size: int, overlap: int) -> RecursiveCharacterTextSplitter:
    """构造切分器；参数校验与旧实现保持一致。"""
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap 必须满足 0 <= overlap < chunk_size")
    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=overlap,
        separators=_SEPARATORS,
        keep_separator="end",
        strip_whitespace=True,
    )


def split_text(text: str, chunk_size: int | None = None, overlap: int | None = None) -> list[str]:
    """把单段文本切成不超过 chunk_size 的片段，相邻片段间重叠 overlap 字符。"""
    # 显式判断 None，避免 overlap=0（合法值）被 `or` 回退成默认值
    chunk_size = settings.CHUNK_SIZE if chunk_size is None else chunk_size
    overlap = settings.CHUNK_OVERLAP if overlap is None else overlap

    text = text.strip()
    if not text:
        return []
    return _build_splitter(chunk_size, overlap).split_text(text)


def build_chunks(
    documents: list,
    base_metadata: dict,
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[Document]:
    """把加载出的 Document 切成 chunk，并按文档级顺序编号 chunk_index。

    :param documents: ``file_loader`` 返回的 Document 列表（也兼容带 text/metadata 的旧对象）
    :param base_metadata: 所有 chunk 共享的元数据（user_id / folder_id / document_id / filename）
    """
    chunk_size = settings.CHUNK_SIZE if chunk_size is None else chunk_size
    overlap = settings.CHUNK_OVERLAP if overlap is None else overlap
    splitter = _build_splitter(chunk_size, overlap)

    chunks: list[Document] = []
    for document in documents:
        text = getattr(document, "page_content", None)
        metadata = getattr(document, "metadata", {})
        if text is None:  # 兼容旧的 LoadedBlock
            text = getattr(document, "text", "")
        for piece in splitter.split_text(text):
            # 块级 metadata 覆盖基础 metadata（sheet_name / heading / page 等）
            chunks.append(
                Document(page_content=piece, metadata={**base_metadata, **metadata})
            )
    for index, chunk in enumerate(chunks):
        chunk.metadata["chunk_index"] = index
    return chunks
