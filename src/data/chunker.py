"""中文年报文本切分：按段落/句子递归切块，保留页码与章节元数据。"""
from __future__ import annotations

import re
from typing import Any

from src.data.schema import DocumentChunk, PageText

HEADING_PATTERN = re.compile(
    r"^(第[一二三四五六七八九十百\d]+[章节部分]|#{1,3}\s|[一二三四五六七八九十]+、|\d+(?:\.\d+)*\s+\S)"
)


def split_text(text: str, chunk_size: int = 800, chunk_overlap: int = 120, by: str = "paragraph") -> list[str]:
    """把长文本切成不超过 chunk_size 的块，相邻块之间保留 chunk_overlap 字符重叠。"""
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")
    text = text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    sep = r"\n\s*\n|\n" if by == "paragraph" else r"(?<=[。！？；!?])"
    units = [u.strip() for u in re.split(sep, text) if u.strip()]
    chunks: list[str] = []
    cur = ""

    for unit in units:
        if len(cur) + len(unit) + (1 if cur else 0) <= chunk_size:
            cur = f"{cur}\n{unit}" if cur else unit
            continue
        if cur:
            chunks.append(cur)
        if len(unit) > chunk_size:
            step = chunk_size - chunk_overlap
            for start in range(0, len(unit), step):
                piece = unit[start : start + chunk_size]
                if not piece.strip():
                    continue
                chunks.append(piece)
                if start + chunk_size >= len(unit):
                    break
            cur = ""
        else:
            tail = chunks[-1][-chunk_overlap:] if chunks and chunk_overlap else ""
            cur = f"{tail}{unit}" if tail else unit

    if cur.strip():
        chunks.append(cur)
    return chunks


def detect_section(text: str) -> str:
    """从页首识别章节标题，找不到则返回空串。"""
    for line in text.splitlines()[:6]:
        line = line.strip()
        if line and len(line) <= 60 and HEADING_PATTERN.match(line):
            return line
    return ""


def chunk_pages(
    pages: list[PageText],
    *,
    report_id: str,
    source: str,
    chunk_size: int = 800,
    chunk_overlap: int = 120,
    by: str = "paragraph",
    namespace: str = "tsa",
    meta: dict[str, Any] | None = None,
) -> list[DocumentChunk]:
    """按页切分并生成稳定 chunk_id（同报告同页同序号结果一致）。"""
    meta = meta or {}
    chunks: list[DocumentChunk] = []
    index = 0
    current_section = ""

    for page in pages:
        section = detect_section(page.text) or current_section
        current_section = section
        for piece in split_text(page.text, chunk_size, chunk_overlap, by):
            pos = page.text.find(piece[:40])
            start = pos if pos >= 0 else 0
            chunks.append(
                DocumentChunk(
                    chunk_id=DocumentChunk.make_id(report_id, page.page_no, index, namespace),
                    text=piece,
                    source=source,
                    page=page.page_no,
                    section=section,
                    chunk_index=index,
                    report_id=report_id,
                    stock_code=str(meta.get("stock_code", "")),
                    company=str(meta.get("company") or meta.get("company_name", "")),
                    company_name=str(meta.get("company_name") or meta.get("company", "")),
                    doc_type=str(meta.get("doc_type", "annual_report")),
                    year=meta.get("year"),
                    char_start=start,
                    char_end=start + len(piece),
                    metadata={"is_table_like": page.is_table_like, **meta},
                )
            )
            index += 1
    return chunks
