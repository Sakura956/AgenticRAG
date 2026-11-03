"""文件加载器：把不同格式的文档解析为「结构化文本块」。

每个块附着来源元数据（sheet_name / heading），供切分后写入 doc_chunks 与 Chroma。
这里只做「解析」，不涉及切分 / embedding / 入库，职责单一，便于后续替换 MinerU 等真实版式还原器。
"""
import asyncio
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class LoadedBlock:
    """一段待切分的原始文本块。"""

    # 文本内容
    text: str
    # 来源元数据（Excel 的 sheet_name、Markdown 的 heading 等）
    metadata: dict[str, str] = field(default_factory=dict)


def _load_txt(path: Path) -> list[LoadedBlock]:
    """纯文本：整体读入，utf-8 解码（异常字节忽略）。"""
    text = path.read_text(encoding="utf-8", errors="ignore")
    return [LoadedBlock(text=text)] if text.strip() else []


def _load_markdown(path: Path) -> list[LoadedBlock]:
    """Markdown：按标题（# 开头行）切成结构块，标题写入 metadata.heading。"""
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    blocks: list[LoadedBlock] = []
    current_heading = ""
    current_lines: list[str] = []
    for line in lines:
        # 一级到六级标题
        if line.startswith("#") and line.lstrip().startswith("#"):
            # 先落盘上一个块
            if current_lines:
                blocks.append(
                    LoadedBlock(text="\n".join(current_lines).strip(), metadata={"heading": current_heading})
                )
            current_heading = line.lstrip("#").strip()
            current_lines = [line]
        else:
            current_lines.append(line)
    if current_lines:
        blocks.append(
            LoadedBlock(text="\n".join(current_lines).strip(), metadata={"heading": current_heading})
        )
    return [b for b in blocks if b.text]


def _load_docx(path: Path) -> list[LoadedBlock]:
    """Word：抽取段落 + 表格文本，合并为全文块。"""
    from docx import Document as DocxDocument

    doc = DocxDocument(str(path))
    parts: list[str] = []
    for block in doc.element.body:
        if block.tag.endswith("}p"):
            # 段落
            text = "".join(node.text or "" for node in block.iter() if node.tag.endswith("}t"))
            if text.strip():
                parts.append(text.strip())
        elif block.tag.endswith("}tbl"):
            # 表格：逐行拼接单元格
            for row in block.iter():
                if row.tag.endswith("}tr"):
                    cells = [
                        "".join(node.text or "" for node in cell.iter() if node.tag.endswith("}t"))
                        for cell in row
                        if cell.tag.endswith("}tc")
                    ]
                    if any(c.strip() for c in cells):
                        parts.append("\t".join(c.strip() for c in cells))
    text = "\n".join(parts)
    return [LoadedBlock(text=text)] if text.strip() else []


def _load_xlsx(path: Path) -> list[LoadedBlock]:
    """Excel：按 sheet 逐个解析，每个 sheet 生成一个块，sheet 名写入 metadata。"""
    from openpyxl import load_workbook

    wb = load_workbook(str(path), data_only=True, read_only=True)
    blocks: list[LoadedBlock] = []
    for ws in wb.worksheets:
        lines: list[str] = []
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v) for v in row]
            if any(c.strip() for c in cells):
                lines.append("\t".join(cells))
        text = "\n".join(lines)
        if text.strip():
            blocks.append(LoadedBlock(text=text, metadata={"sheet_name": ws.title}))
    wb.close()
    return blocks


def _load_pdf(path: Path) -> list[LoadedBlock]:
    """PDF：用 pypdf 逐页抽取文本；扫描件需替换为 MinerU 做版式还原。

    阶段 2 先以 pypdf 占位解耦，便于后续无痛替换 MinerU。
    """
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    blocks: list[LoadedBlock] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            blocks.append(LoadedBlock(text=text.strip()))
    return blocks


# 扩展名 → 加载函数映射（不含点，统一小写）
_LOADERS = {
    "txt": _load_txt,
    "md": _load_markdown,
    "docx": _load_docx,
    "xlsx": _load_xlsx,
    "pdf": _load_pdf,
}


async def load_document(storage_path: str, file_ext: str) -> list[LoadedBlock]:
    """按扩展名分派加载器，返回结构化文本块。

    解析库均为同步实现，放到线程池执行，避免阻塞事件循环。
    """
    path = Path(storage_path)
    ext = file_ext.lower().lstrip(".")
    loader = _LOADERS.get(ext)
    if loader is None:
        raise ValueError(f"不支持的文件格式：{file_ext}")
    return await asyncio.to_thread(loader, path)