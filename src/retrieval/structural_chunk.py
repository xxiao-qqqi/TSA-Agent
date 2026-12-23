"""结构感知切块（RQ1）：按中文年报章节切分并注入元数据。

与朴素定长切块（naive_chunk）对照，用于验证「结构感知索引」的消融收益。
每个 chunk 携带 company / year / doc_type / section 元数据，供检索过滤与
时效感知重排使用。
"""
from __future__ import annotations

import re
from typing import Any, TypedDict

# 中文年报常见章节标题模式（一级/二级）
SECTION_PATTERNS = [
    re.compile(r"^\s*第[一二三四五六七八九十百\d]+节\s+.{1,40}$"),
    re.compile(r"^\s*[一二三四五六七八九十]+、\s*.{1,40}$"),
    re.compile(r"^\s*（[一二三四五六七八九十]+）\s*.{1,40}$"),
    re.compile(r"^\s*\d+(?:\.\d+)*\s+[^\d].{1,40}$"),
]

# 供应链风险相关高频章节，用于章节级加权/路由
RISK_SECTION_KEYWORDS = ("风险", "供应商", "客户", "重要事项", "经营情况", "财务报告", "处罚", "诉讼")


class Chunk(TypedDict, total=False):
    """带元数据的检索片段；与 src.agents.state.Document 兼容。"""

    chunk_id: str
    text: str
    company: str
    year: int | None
    doc_type: str
    section: str
    page: int | None
    source: str


def _is_heading(line: str) -> bool:
    line = line.strip()
    if not line or len(line) > 48:
        return False
    return any(p.match(line) for p in SECTION_PATTERNS)


def _split_sentences(text: str) -> list[str]:
    """按中文句末标点切句，保留标点，避免把数字/小数点切开。"""
    parts = re.split(r"(?<=[。！？；!?])\s*", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _window_words(
    sentences: list[str], chunk_size: int, chunk_overlap: int
) -> list[str]:
    """按句子组装定长窗口，尽量不截断句子。"""
    chunks: list[str] = []
    buf = ""
    for sent in sentences:
        if buf and len(buf) + len(sent) > chunk_size:
            chunks.append(buf.strip())
            # 保留尾部若干字符作为重叠上下文
            tail = buf[-chunk_overlap:] if chunk_overlap > 0 else ""
            buf = (tail + sent).strip()
        else:
            buf = (buf + sent).strip()
        while len(buf) > chunk_size * 1.5 and chunk_overlap < chunk_size:
            # 单句超长时强行按字符切分
            chunks.append(buf[:chunk_size].strip())
            buf = buf[chunk_size - chunk_overlap :].strip()
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


def naive_chunk(
    text: str, chunk_size: int = 800, chunk_overlap: int = 120, source: str = "unknown"
) -> list[Chunk]:
    """朴素定长切块基线：无章节识别、无元数据。"""
    chunks: list[Chunk] = []
    for i, part in enumerate(_window_words(_split_sentences(text), chunk_size, chunk_overlap)):
        chunks.append(
            Chunk(
                chunk_id=f"naive-{i:04d}",
                text=part,
                company="",
                year=None,
                doc_type="unknown",
                section="",
                page=None,
                source=source,
            )
        )
    return chunks


def parse_annual_report(
    text: str,
    company: str = "",
    year: int | None = None,
    doc_type: str = "annual_report",
    chunk_size: int = 800,
    chunk_overlap: int = 120,
    source: str = "unknown",
    page_map: list[tuple[int, int]] | None = None,
) -> list[Chunk]:
    """按章节解析年报文本并生成带元数据的 chunk 列表。

    Args:
        text: 全文文本（PDF 解析后）。
        company: 公司简称，如「贵州茅台」。
        year: 报告所属年份，如 2024。
        doc_type: annual_report / violation / chain / financial。
        chunk_size: 单块目标字符数。
        chunk_overlap: 相邻块重叠字符数。
        source: 来源文件名。
        page_map: 可选 [(char_start, page_no), ...]，用于回填页码。
    """
    sections: list[tuple[str, list[str]]] = [("正文", [])]
    major = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _is_heading(stripped):
            if re.match(r"^\s*第[一二三四五六七八九十百\d]+节", stripped):
                major = stripped
                section_name = stripped
            else:
                section_name = f"{major} > {stripped}" if major else stripped
            sections.append((section_name, []))
        else:
            sections[-1][1].append(stripped)

    chunks: list[Chunk] = []
    seq = 0
    for section_name, lines in sections:
        body = "".join(lines)
        if not body.strip():
            continue
        for part in _window_words(_split_sentences(body), chunk_size, chunk_overlap):
            seq += 1
            chunk: Chunk = Chunk(
                chunk_id=f"{company or 'doc'}-{year or 'na'}-{doc_type}-{seq:04d}",
                text=part,
                company=company,
                year=year,
                doc_type=doc_type,
                section=section_name,
                page=None,
                source=source,
            )
            if page_map:
                pos = text.find(part[:24])
                if pos >= 0:
                    for start, page_no in page_map:
                        if pos >= start:
                            chunk["page"] = page_no
                        else:
                            break
            chunks.append(chunk)
    return chunks


def metadata_filter(
    chunks: list[Chunk],
    company: str | None = None,
    years: list[int] | None = None,
    doc_types: list[str] | None = None,
) -> list[Chunk]:
    """按元数据过滤候选片段；条件为 None 时不限制。"""
    out = chunks
    if company:
        out = [c for c in out if not c.get("company") or c.get("company") == company]
    if years:
        out = [c for c in out if c.get("year") is None or c.get("year") in years]
    if doc_types:
        out = [c for c in out if c.get("doc_type") in doc_types]
    return out


def is_risk_section(section: str) -> bool:
    return any(k in section for k in RISK_SECTION_KEYWORDS)
