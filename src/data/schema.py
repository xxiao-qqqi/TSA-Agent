"""数据层核心数据结构（PDF 页、报告元信息、检索 chunk、评测 QA、财务记录）。"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class PageText(BaseModel):
    """单页解析结果。"""

    page_no: int = Field(ge=1)
    text: str
    char_count: int = 0
    is_table_like: bool = False

    @classmethod
    def build(cls, page_no: int, text: str) -> "PageText":
        clean = text.replace("\xa0", " ").replace("\r\n", "\n")
        clean = "\n".join(line.rstrip() for line in clean.splitlines())
        return cls(
            page_no=page_no,
            text=clean.strip(),
            char_count=len(clean.strip()),
            is_table_like=clean.count("|") >= 8 or clean.count("\t") >= 8,
        )


class ReportMeta(BaseModel):
    """一份年报/文档的元信息与解析状态。"""

    report_id: str
    stock_code: str = ""
    company: str = ""
    company_name: str = ""
    doc_type: str = "annual_report"
    year: int | None = None
    source_file: str
    sha256: str
    page_count: int
    parsed_pages: int
    skipped_pages: list[int] = Field(default_factory=list)
    engine: str
    parsed_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @classmethod
    def make_id(cls, sha256: str, namespace: str = "tsa") -> str:
        return f"{namespace}-{sha256[:12]}"


class DocumentChunk(BaseModel):
    """写入 data/processed/chunks.jsonl 并供检索链路消费的最小单元。"""

    chunk_id: str
    text: str
    source: str
    page: int | None = None
    section: str = ""
    chunk_index: int = 0
    report_id: str = ""
    stock_code: str = ""
    company: str = ""
    company_name: str = ""
    doc_type: str = "annual_report"
    year: int | None = None
    char_start: int = 0
    char_end: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def make_id(cls, report_id: str, page: int | None, chunk_index: int, namespace: str = "tsa") -> str:
        key = f"{namespace}:{report_id}:{page}:{chunk_index}"
        return f"{namespace}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:12]}"

    def to_chunk(self) -> dict[str, Any]:
        """转换为 src.retrieval.structural_chunk.Chunk 兼容格式。"""
        return {
            "chunk_id": self.chunk_id,
            "text": self.text,
            "company": self.company or self.company_name,
            "year": self.year,
            "doc_type": self.doc_type,
            "section": self.section,
            "page": self.page,
            "source": self.source,
        }

    def to_state_doc(self) -> dict[str, Any]:
        """转换为 src.agents.state.Document 可直接使用的字典格式。"""
        return {
            "chunk_id": self.chunk_id,
            "text": self.text,
            "source": self.source,
            "page": self.page,
            "score": None,
            "company": self.company or self.company_name,
            "year": self.year,
            "doc_type": self.doc_type,
            "section": self.section,
        }


class QAItem(BaseModel):
    """benchmark 评测样本：问题、参考答案与证据 chunk。"""

    qa_id: str
    question: str
    answer: str
    evidence_chunk_ids: list[str] = Field(default_factory=list)
    source: str = ""
    question_type: Literal["factual", "numeric", "comparative", "reasoning"] = "factual"
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    metadata: dict[str, Any] = Field(default_factory=dict)


class FinancialRecord(BaseModel):
    """结构化财务指标（tushare / akshare / CSV 统一格式）。"""

    stock_code: str
    year: int
    indicator: str
    value: float | None = None
    unit: str = ""
    source: str = ""


class IngestReport(BaseModel):
    """一次入库运行的汇总结果。"""

    status: Literal["ok", "partial", "failed"] = "ok"
    report_count: int = 0
    total_pages: int = 0
    skipped_pages: int = 0
    total_chunks: int = 0
    manifest_path: str = ""
    chunks_path: str = ""
    errors: list[str] = Field(default_factory=list)
