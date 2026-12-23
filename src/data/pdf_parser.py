"""PDF 解析：pymupdf 主引擎，pdfplumber 用于表格页或作为备选引擎。"""
from __future__ import annotations

from pathlib import Path

from src.data.schema import PageText


def parse_pdf(
    path: str | Path,
    engine: str = "pymupdf",
    min_page_chars: int = 20,
) -> tuple[list[PageText], int, list[int]]:
    """解析 PDF，返回 (有效页列表, 总页数, 跳过的页号列表)。

    页号从 1 开始，与年报页码及引用格式一致。
    """
    file_path = Path(path)
    if engine == "pymupdf":
        pages, total = _parse_with_pymupdf(file_path)
    elif engine == "pdfplumber":
        pages, total = _parse_with_pdfplumber(file_path)
    else:
        raise ValueError(f"Unsupported pdf engine: {engine}")

    valid: list[PageText] = []
    skipped: list[int] = []
    for page in pages:
        if page.char_count < min_page_chars:
            skipped.append(page.page_no)
        else:
            valid.append(page)
    return valid, total, skipped


def _parse_with_pymupdf(path: Path) -> tuple[list[PageText], int]:
    import pymupdf  # 避免已弃用的 fitz 接口

    with pymupdf.open(path) as doc:
        pages = [PageText.build(i + 1, page.get_text("text")) for i, page in enumerate(doc)]
    return pages, len(pages)


def _parse_with_pdfplumber(path: Path) -> tuple[list[PageText], int]:
    import pdfplumber

    pages: list[PageText] = []
    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages):
            pages.append(PageText.build(i + 1, page.extract_text() or ""))
    return pages, len(pages)


def extract_table_text(path: str | Path, page_no: int) -> str:
    """提取指定页的表格并转为 Markdown 风格文本，供表格型年报页使用。"""
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        if page_no < 1 or page_no > len(pdf.pages):
            raise IndexError(f"page_no {page_no} out of range (1..{len(pdf.pages)})")
        tables = pdf.pages[page_no - 1].extract_tables() or []
    lines: list[str] = []
    for table in tables:
        for row in table:
            cells = [(c or "").replace("\n", " ").replace("|", "/").strip() for c in row]
            if any(cells):
                lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
