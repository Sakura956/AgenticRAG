"""文件加载器：把不同格式的文档解析为 LangChain ``Document``。

实现方式：每个格式一个 ``BaseLoader`` 子类，``lazy_load()`` 产出 ``Document``，
由 ``load_document()`` 统一在线程池中调用（解析库均为同步实现）。

只做「解析」，不涉及切分 / embedding / 入库。后续换成 ``PyPDFLoader``、
``UnstructuredLoader`` 等官方加载器时，只需替换对应子类，上层无需改动。
"""
import asyncio
from pathlib import Path

from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document


class _TextLoader(BaseLoader):
    """纯文本：整体读入，utf-8 解码（异常字节忽略）。"""

    def __init__(self, path: Path) -> None:
        self._path = path

    def lazy_load(self):
        text = self._path.read_text(encoding="utf-8", errors="ignore")
        if text.strip():
            yield Document(page_content=text, metadata={"source": self._path.name})


class _MarkdownLoader(BaseLoader):
    """Markdown：按标题切成结构块，标题写入 ``metadata.heading``。"""

    def __init__(self, path: Path) -> None:
        self._path = path

    def lazy_load(self):
        lines = self._path.read_text(encoding="utf-8", errors="ignore").splitlines()
        current_heading = ""
        current_lines: list[str] = []

        def emit():
            text = "\n".join(current_lines).strip()
            if text:
                yield Document(
                    page_content=text,
                    metadata={"source": self._path.name, "heading": current_heading},
                )

        for line in lines:
            if line.lstrip().startswith("#"):
                yield from emit()
                current_heading = line.lstrip("#").strip()
                current_lines = [line]
            else:
                current_lines.append(line)
        yield from emit()


class _DocxLoader(BaseLoader):
    """Word：抽取段落 + 表格文本，合并为全文块。"""

    def __init__(self, path: Path) -> None:
        self._path = path

    def lazy_load(self):
        from docx import Document as DocxDocument

        doc = DocxDocument(str(self._path))
        parts: list[str] = []
        for block in doc.element.body:
            if block.tag.endswith("}p"):
                text = "".join(
                    node.text or "" for node in block.iter() if node.tag.endswith("}t")
                )
                if text.strip():
                    parts.append(text.strip())
            elif block.tag.endswith("}tbl"):
                for row in block.iter():
                    if row.tag.endswith("}tr"):
                        cells = [
                            "".join(
                                node.text or ""
                                for node in cell.iter()
                                if node.tag.endswith("}t")
                            )
                            for cell in row
                            if cell.tag.endswith("}tc")
                        ]
                        if any(c.strip() for c in cells):
                            parts.append("\t".join(c.strip() for c in cells))
        text = "\n".join(parts)
        if text.strip():
            yield Document(page_content=text, metadata={"source": self._path.name})


class _ExcelLoader(BaseLoader):
    """Excel：每个 sheet 产出一个 Document，sheet 名写入 ``metadata.sheet_name``。"""

    def __init__(self, path: Path) -> None:
        self._path = path

    def lazy_load(self):
        from openpyxl import load_workbook

        wb = load_workbook(str(self._path), data_only=True, read_only=True)
        try:
            for ws in wb.worksheets:
                lines: list[str] = []
                for row in ws.iter_rows(values_only=True):
                    cells = ["" if v is None else str(v) for v in row]
                    if any(c.strip() for c in cells):
                        lines.append("\t".join(cells))
                text = "\n".join(lines)
                if text.strip():
                    yield Document(
                        page_content=text,
                        metadata={"source": self._path.name, "sheet_name": ws.title},
                    )
        finally:
            wb.close()


class _PdfLoader(BaseLoader):
    """PDF：逐页抽取文本；扫描件需替换为 MinerU 做版式还原。"""

    def __init__(self, path: Path) -> None:
        self._path = path

    def lazy_load(self):
        from pypdf import PdfReader

        reader = PdfReader(str(self._path))
        for page_no, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            if text.strip():
                yield Document(
                    page_content=text.strip(),
                    metadata={"source": self._path.name, "page": page_no},
                )


# 扩展名 → 加载器（不含点，统一小写）
_LOADERS = {
    "txt": _TextLoader,
    "md": _MarkdownLoader,
    "docx": _DocxLoader,
    "xlsx": _ExcelLoader,
    "pdf": _PdfLoader,
}

# 加载文件内容
async def load_document(storage_path: str, file_ext: str) -> list[Document]:
    """按扩展名分派加载器，返回 LangChain ``Document`` 列表。"""
    path = Path(storage_path)
    ext = file_ext.lower().lstrip(".")
    loader_cls = _LOADERS.get(ext)
    if loader_cls is None:
        raise ValueError(f"不支持的文件格式：{file_ext}")
    return await asyncio.to_thread(loader_cls(path).load)
