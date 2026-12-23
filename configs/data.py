"""数据层配置：原始资料目录、解析引擎、切分参数与财务数据接入方式。"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_CONFIG_PATH = Path(__file__).with_name("data.yaml")


class DataConfig(BaseModel):
    raw_dir: Path = Path("data/raw")
    processed_dir: Path = Path("data/processed")
    benchmark_dir: Path = Path("data/benchmark")
    manifest_file: Path = Path("data/processed/manifest.json")
    chunks_file: Path = Path("data/processed/chunks.jsonl")
    benchmark_file: Path = Path("data/benchmark/qa.jsonl")

    pdf_engine: Literal["pymupdf", "pdfplumber"] = "pymupdf"
    min_page_chars: int = Field(20, ge=0)
    chunk_size: int = Field(800, gt=0)
    chunk_overlap: int = Field(120, ge=0)
    chunk_by: Literal["paragraph", "sentence"] = "paragraph"
    id_namespace: str = "tsa"

    financial_provider: Literal["none", "csv", "tushare", "akshare"] = "none"
    financial_csv: Path | None = None
    tushare_token_env: str = "TUSHARE_TOKEN"

    @classmethod
    def from_yaml(cls, path: str | Path = DEFAULT_DATA_CONFIG_PATH) -> "DataConfig":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls.model_validate(raw)

    def to_dict(self) -> dict:
        return self.model_dump(mode="json")

    def save_yaml(self, path: str | Path) -> None:
        Path(path).write_text(
            yaml.safe_dump(self.to_dict(), allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def resolve(self, base_dir: Path | str = PROJECT_ROOT) -> "DataConfig":
        """把相对路径解析为绝对路径，便于从任意工作目录运行。"""
        base = Path(base_dir)
        fields = {
            k: (base / v if not Path(v).is_absolute() else Path(v))
            for k, v in self.to_dict().items()
            if k in {
                "raw_dir", "processed_dir", "benchmark_dir", "manifest_file",
                "chunks_file", "benchmark_file", "financial_csv",
            }
            and v is not None
        }
        return self.model_copy(update=fields)
