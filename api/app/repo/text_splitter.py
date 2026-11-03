"""文本切分器：把加载出的文本块切成固定长度、带重叠的 chunk。

算法等价于 LangChain 的 RecursiveCharacterTextSplitter（chunk_size=800 / overlap=120），
这里用纯 Python 自实现，避免为单一能力引入重量级依赖。切分优先在换行处切分，
尽量不把表格行 / 段落从中间硬断。
"""
from dataclasses import dataclass, field

from app.config.settings import get_settings

settings = get_settings()


@dataclass
class Chunk:
    """一个待入库的切片。"""

    # 切片文本
    text: str
    # 完整元数据（含 user_id / folder_id / document_id / filename / chunk_index 等）
    metadata: dict = field(default_factory=dict)


def _find_cut(text: str, start: int, chunk_size: int) -> int:
    """在 [start, start+chunk_size] 内就近找换行作为软切点。

    找不到合适换行时回退到 start+chunk_size 硬切。
    """
    end = start + chunk_size
    if end >= len(text):
        return len(text)
    # 只回看末尾约 200 字符内的换行，避免切点回退太远导致 chunk 过短
    lookback = min(200, chunk_size)
    window = text[end - lookback : end]
    pos = window.rfind("\n")
    if pos != -1:
        return end - lookback + pos + 1  # 切在换行之后，保留整行
    return end


def split_text(text: str, chunk_size: int | None = None, overlap: int | None = None) -> list[str]:
    """把单段文本切成不超过 chunk_size 的片段，相邻片段间重叠 overlap 字符。"""
    # 显式判断 None，避免 overlap=0（合法值）被 `or` 回退成默认值
    chunk_size = settings.CHUNK_SIZE if chunk_size is None else chunk_size
    overlap = settings.CHUNK_OVERLAP if overlap is None else overlap

    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap 必须满足 0 <= overlap < chunk_size")

    text = text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = _find_cut(text, start, chunk_size)
        chunks.append(text[start:end])
        if end >= n:
            break
        # 至少前进 1 个字符：软切点可能提前很多，若直接回退 overlap 会原地打转
        start = max(end - overlap, start + 1)
    return chunks


def build_chunks(
    blocks: list,
    base_metadata: dict,
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[Chunk]:
    """把文本块切成 chunk，并按文档级顺序编号 chunk_index。

    :param blocks: LoadedBlock 列表（来自 file_loader）
    :param base_metadata: 所有 chunk 共享的元数据（user_id / folder_id / document_id / filename）
    """
    chunks: list[Chunk] = []
    for block in blocks:
        for text in split_text(block.text, chunk_size, overlap):
            chunks.append(Chunk(text=text, metadata=dict(base_metadata, **block.metadata)))
    # 统一按文档内顺序补 chunk_index
    for index, chunk in enumerate(chunks):
        chunk.metadata["chunk_index"] = index
    return chunks