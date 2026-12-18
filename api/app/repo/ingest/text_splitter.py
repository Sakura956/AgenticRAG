"""文本切分器：基于 LangChain ``RecursiveCharacterTextSplitter``。

中文场景的关键是自定义 ``separators``：默认的 ``["\\n\\n", "\\n", " ", ""]``
在中文里几乎没有空格可用，会退化成按字符硬切。这里补上中文标点，
让切点优先落在句子边界上。

输入 / 输出统一使用 LangChain ``Document``，元数据随 document 向下游传递。
"""
from langchain_core.documents import Document
# 文本切分器：基于 LangChain ``RecursiveCharacterTextSplitter``。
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
        chunk_size=chunk_size,#每个 chunk 最大字符数
        chunk_overlap=overlap,#相邻 chunk 重叠字符数
        separators=_SEPARATORS,#切分符
        keep_separator="end",#是否保留切分符
        strip_whitespace=True,#是否去掉首尾空格
    )

#单文本字符串切分，返回片段列表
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

    """
    核心逻辑：
    1.创建 splitter 实例；
    2.循环每一个原始 Document（pdf 一页 /excel 一个 sheet /md 一个标题块）
    3.取出正文page_content、原始 metadata，切分成多个文本片段piece，元数据合并{**base_metadata, **metadata}
    4.收集全部切分后的 Document 到 chunks 列表中
    5.全局统一编号chunk_index：对整个文档所有 chunk 从 0 开始顺序编号，写入 metadata

    其中chunk_index非常关键，
    MySQL的doc_chunks表保存chunk_index；
    Chroma 向量库 metadata 携带chunk_index；
    检索溯源、来源引用[1]、删除 chunk、向量重建全部依赖这个编号。
    """
    chunk_size = settings.CHUNK_SIZE if chunk_size is None else chunk_size
    overlap = settings.CHUNK_OVERLAP if overlap is None else overlap
    splitter = _build_splitter(chunk_size, overlap)#构造切分器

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
