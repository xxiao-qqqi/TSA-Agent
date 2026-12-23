"""年报入库：扫描 data/raw -> 解析 PDF -> 切分 -> 生成 chunks.jsonl 与 manifest.json。

产物不入库（见 .gitignore），每次运行基于 raw_dir 全量重建，保证幂等。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from configs.data import PROJECT_ROOT, DataConfig
from src.data.chunker import chunk_pages
from src.data.pdf_parser import parse_pdf
from src.data.schema import DocumentChunk, IngestReport, ReportMeta, sha256_file

STOCK_CODE_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
YEAR_RE = re.compile(r"(?<!\d)(20\d{2}|19\d{2})(?!\d)")
DOC_TYPE_RULES = (
    ("violation", ("违规", "处罚", "诉讼", "监管", "问询", "警示")),
    ("chain", ("供应链", "供应商", "客户", "产业链", "chain")),
    ("financial", ("财务", "报表", "指标", "financial")),
)


def infer_doc_type(filename: str) -> str:
    """按文件名推断文档类型，对齐 tsa_graph.EXPERT_DOC_TYPES。"""
    for doc_type, keywords in DOC_TYPE_RULES:
        if any(k in filename for k in keywords):
            return doc_type
    return "annual_report"


def parse_filename_meta(filename: str) -> dict[str, Any]:
    """从文件名启发式提取 stock_code / company / company_name / year / doc_type。"""
    stem = Path(filename).stem
    code_m = STOCK_CODE_RE.search(stem)
    year_m = YEAR_RE.search(stem)
    # 新命名规范 {code}_{简称}_{year}...：优先取第二段作为公司简称，避免违规公告等后缀污染
    parts = [p for p in stem.split("_") if p.strip()]
    company = ""
    if len(parts) >= 2 and code_m and code_m.group(1) in parts[0]:
        candidate = YEAR_RE.sub("", parts[1])
        candidate = re.sub(r"年度报告|年年度|年报|摘要|全文|正文|公告", "", candidate)
        candidate = re.sub(r"[\s_\-.]+", "", candidate).strip()
        if candidate:
            company = candidate
    if not company:
        company = STOCK_CODE_RE.sub("", stem)
        company = YEAR_RE.sub("", company)
        company = re.sub(r"年度报告|年年度|年报|摘要|全文|正文|公告", "", company)
        company = re.sub(r"[\s_\-.]+", "", company).strip()
    return {
        "stock_code": code_m.group(1) if code_m else "",
        "company": company,
        "company_name": company,
        "year": int(year_m.group(1)) if year_m else None,
        "doc_type": infer_doc_type(stem),
    }


def load_chunks(path: str | Path = "data/processed/chunks.jsonl") -> list[DocumentChunk]:
    """读取切分产物，供检索层与 LangGraph 直接消费。"""
    target = Path(path)
    if not target.exists():
        return []
    chunks: list[DocumentChunk] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if line.strip():
            chunks.append(DocumentChunk.model_validate_json(line))
    return chunks


def ingest(
    config: DataConfig | None = None,
    raw_dir: str | Path | None = None,
    base_dir: Path | str = PROJECT_ROOT,
) -> IngestReport:
    """执行一次全量入库，返回统计报告。"""
    cfg = (config or DataConfig.from_yaml()).resolve(base_dir)
    source_dir = Path(raw_dir) if raw_dir is not None else cfg.raw_dir
    if not source_dir.exists():
        source_dir.mkdir(parents=True, exist_ok=True)

    pdf_files = sorted(p for p in source_dir.rglob("*") if p.suffix.lower() == ".pdf")
    all_chunks: list[DocumentChunk] = []
    report_entries: list[dict[str, Any]] = []
    errors: list[str] = []
    total_pages = 0
    skipped_pages = 0

    for pdf in pdf_files:
        try:
            digest = sha256_file(pdf)
            report_id = ReportMeta.make_id(digest, cfg.id_namespace)
            valid_pages, pages_count, skipped = parse_pdf(
                pdf, engine=cfg.pdf_engine, min_page_chars=cfg.min_page_chars
            )
            name_meta = parse_filename_meta(pdf.name)
            report_chunks = chunk_pages(
                valid_pages,
                report_id=report_id,
                source=pdf.name,
                chunk_size=cfg.chunk_size,
                chunk_overlap=cfg.chunk_overlap,
                by=cfg.chunk_by,
                namespace=cfg.id_namespace,
                meta=name_meta,
            )
            meta = ReportMeta(
                report_id=report_id,
                stock_code=name_meta["stock_code"],
                company=name_meta["company"],
                company_name=name_meta["company_name"],
                doc_type=name_meta["doc_type"],
                year=name_meta["year"],
                source_file=str(pdf.relative_to(source_dir)) if pdf.is_relative_to(source_dir) else pdf.name,
                sha256=digest,
                page_count=pages_count,
                parsed_pages=len(valid_pages),
                skipped_pages=skipped,
                engine=cfg.pdf_engine,
            )
            all_chunks.extend(report_chunks)
            report_entries.append({**meta.model_dump(), "chunk_count": len(report_chunks)})
            total_pages += pages_count
            skipped_pages += len(skipped)
        except Exception as exc:  # noqa: BLE001 - 单份文件损坏不应中断整批入库
            errors.append(f"{pdf.name}: {type(exc).__name__}: {exc}")

    cfg.processed_dir.mkdir(parents=True, exist_ok=True)
    cfg.chunks_file.parent.mkdir(parents=True, exist_ok=True)
    cfg.chunks_file.write_text(
        "\n".join(json.dumps(c.model_dump(), ensure_ascii=False) for c in all_chunks)
        + ("\n" if all_chunks else ""),
        encoding="utf-8",
    )
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "raw_dir": str(source_dir),
        "config": cfg.to_dict(),
        "report_count": len(report_entries),
        "total_chunks": len(all_chunks),
        "reports": report_entries,
        "errors": errors,
    }
    cfg.manifest_file.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    status = "ok" if not errors else ("partial" if report_entries else "failed")
    return IngestReport(
        status=status,
        report_count=len(report_entries),
        total_pages=total_pages,
        skipped_pages=skipped_pages,
        total_chunks=len(all_chunks),
        manifest_path=str(cfg.manifest_file),
        chunks_path=str(cfg.chunks_file),
        errors=errors,
    )


__all__ = ["ingest", "load_chunks", "parse_filename_meta"]
