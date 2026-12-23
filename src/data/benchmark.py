"""Benchmark 评测集读写（JSONL，每行一个 QAItem）。"""
from __future__ import annotations

import json
from pathlib import Path

from src.data.schema import QAItem


def load_benchmark(path: str | Path = "data/benchmark/qa.jsonl") -> list[QAItem]:
    target = Path(path)
    if not target.exists():
        return []
    return [QAItem.model_validate_json(line) for line in target.read_text(encoding="utf-8").splitlines() if line.strip()]


def save_benchmark(items: list[QAItem], path: str | Path = "data/benchmark/qa.jsonl") -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "\n".join(json.dumps(i.model_dump(), ensure_ascii=False) for i in items) + ("\n" if items else ""),
        encoding="utf-8",
    )
