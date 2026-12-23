"""数据层端到端冒烟测试：生成测试 PDF -> 入库 -> 切分 -> 喂给 LangGraph。

运行：
    python experiments/smoke_data.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from configs.data import DataConfig
from src.data.benchmark import load_benchmark
from src.data.financial import build_financial_fetcher
from src.data.ingest import ingest, load_chunks, parse_filename_meta
from src.retrieval.structural_chunk import Chunk, metadata_filter

CJK_FONT_CANDIDATES = [
    Path("C:/Windows/Fonts/msyh.ttc"),  # Windows 微软雅黑
    Path("/System/Library/Fonts/PingFang.ttc"),  # macOS
    Path("/System/Library/Fonts/STHeiti Light.ttc"),
    Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),  # Linux
    Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
]
CJK_FONT = next((p for p in CJK_FONT_CANDIDATES if p.exists()), CJK_FONT_CANDIDATES[0])
PAGES = [
    (
        "第一节 主要财务数据\n"
        "2024 年度公司实现营业收入 128.6 亿元，同比增长 12.4%，主要来自主营业务产品销量提升。\n"
        "报告期内研发投入 9.8 亿元，占营业收入比例为 7.6%，较上年提高 0.9 个百分点。"
    ),
    (
        "第二节 利润分配\n"
        "公司拟每 10 股派发现金红利 3.50 元（含税），合计派现约 14.2 亿元。"
    ),
    "",  # 空白页：验证 min_page_chars 跳过逻辑
]


def make_test_pdf(path: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    for content in PAGES:
        page = doc.new_page()
        if content:
            if CJK_FONT.exists():
                page.insert_font(fontname="cjk", fontfile=str(CJK_FONT))
                page.insert_text((50, 60), content, fontname="cjk", fontsize=11)
            else:
                page.insert_text((50, 60), content.encode("ascii", "ignore").decode(), fontsize=11)
    doc.save(path)
    doc.close()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="tsa_data_smoke_") as tmp:
        root = Path(tmp)
        raw, processed, benchmark = root / "raw", root / "processed", root / "benchmark"
        raw.mkdir()
        pdf_path = raw / "600519_贵州茅台_2024年报.pdf"
        make_test_pdf(pdf_path)

        cfg = DataConfig(
            raw_dir=raw,
            processed_dir=processed,
            benchmark_dir=benchmark,
            manifest_file=processed / "manifest.json",
            chunks_file=processed / "chunks.jsonl",
            benchmark_file=benchmark / "qa.jsonl",
            pdf_engine="pymupdf",
            min_page_chars=20,
            chunk_size=120,
            chunk_overlap=20,
        )

        report = ingest(cfg)
        print("入库结果:", report.model_dump())
        assert report.status == "ok", report.errors
        assert report.report_count == 1
        assert report.total_pages == 3
        assert report.skipped_pages == 1
        assert report.total_chunks >= 2

        chunks = load_chunks(cfg.chunks_file)
        assert len(chunks) == report.total_chunks
        first = chunks[0]
        assert first.stock_code == "600519"
        assert first.company == "贵州茅台"
        assert first.company_name == "贵州茅台"
        assert first.doc_type == "annual_report"
        assert first.year == 2024
        assert first.page is not None and first.page >= 1
        assert first.section.startswith("第一节")
        print("首块元信息:", first.chunk_id, "page=", first.page, "section=", first.section, "chars=", len(first.text))

        # 幂等性：重复入库得到相同 chunk_id
        ingest(cfg)
        assert [c.chunk_id for c in load_chunks(cfg.chunks_file)] == [c.chunk_id for c in chunks]

        # 与检索层 Chunk / 元数据过滤兼容
        retriever_chunks: list[Chunk] = [Chunk(c.to_chunk()) for c in chunks]
        assert all(k in retriever_chunks[0] for k in ("company", "year", "doc_type", "section", "page", "source"))
        filtered = metadata_filter(retriever_chunks, company="贵州茅台", years=[2024], doc_types=["annual_report"])
        assert len(filtered) == len(chunks)
        assert metadata_filter(retriever_chunks, company="其他公司") == []
        state_docs = [c.to_state_doc() for c in chunks]
        assert all("chunk_id" in d and "text" in d for d in state_docs)
        print("检索层兼容: Chunk 字段齐全，元数据过滤命中", len(filtered), "块")

        # 财务 CSV 适配器
        csv_path = root / "financial.csv"
        csv_path.write_text(
            "stock_code,year,indicator,value,unit\n600519,2024,revenue,128.6,亿元\n", encoding="utf-8"
        )
        fin_cfg = cfg.model_copy(update={"financial_provider": "csv", "financial_csv": csv_path})
        fetcher = build_financial_fetcher(fin_cfg)
        assert fetcher is not None
        fin = fetcher("营业收入", stock_code="600519", year=2024)
        assert fin["records"][0]["value"] == 128.6

    example = load_benchmark(Path(__file__).resolve().parents[1] / "data/benchmark/qa.example.jsonl")
    assert len(example) == 2
    assert parse_filename_meta("600519_贵州茅台_2024年报.pdf")["year"] == 2024

    print("=" * 60)
    print("DATA LAYER SMOKE TEST PASSED")


if __name__ == "__main__":
    main()
