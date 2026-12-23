"""逐级消融实验运行入口。

用法：
    python experiments/run_ablation.py \
        --benchmark data/benchmark/qa.jsonl \
        --chunks data/processed/chunks.jsonl \
        --out outputs/ablation

基准 JSONL 每行字段：
    {"id": "q001", "question": "...", "gold_answer": "...", "year": 2024,
     "company": "示例科技公司"}

chunks JSONL 每行与 src.retrieval.structural_chunk.Chunk 一致。
输出的指标为离线代理口径；接入真实 LLM 后可在 configurable 中注入
evaluator / verifier_llm / retriever 替换对应节点。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from configs.experiment import ExperimentConfig, ablation_chain
from src.agents.tsa_graph import run_tsa_agent
from src.retrieval.temporal_rerank import temporal_mismatch_rate

NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?%?")


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def proxy_accuracy(answer: str, gold: str) -> float:
    """离线代理正确率：答案中的关键数值命中 gold 的比例。"""
    gold_nums = set(NUMBER_PATTERN.findall(gold or ""))
    if not gold_nums:
        return 0.0
    ans_nums = set(NUMBER_PATTERN.findall(answer or ""))
    return round(len(gold_nums & ans_nums) / len(gold_nums), 4)


def top_k_hit(docs: list[dict], gold: str, k: int = 5) -> float:
    """Top-k 命中率：前 k 条证据中是否覆盖 gold 的关键数值。"""
    gold_nums = set(NUMBER_PATTERN.findall(gold or ""))
    if not gold_nums:
        return 0.0
    corpus = " ".join(d.get("text", "") for d in docs[:k])
    found = set(NUMBER_PATTERN.findall(corpus))
    return round(len(gold_nums & found) / len(gold_nums), 4)


def main() -> None:
    parser = argparse.ArgumentParser(description="TSA-Agent 逐级消融实验")
    parser.add_argument("--benchmark", type=Path, default=Path("data/benchmark/qa.jsonl"))
    parser.add_argument("--chunks", type=Path, default=Path("data/processed/chunks.jsonl"))
    parser.add_argument("--out", type=Path, default=Path("outputs/ablation"))
    parser.add_argument("--config", type=Path, default=None, help="可选 ExperimentConfig YAML")
    args = parser.parse_args()

    benchmark_path = args.benchmark
    if not benchmark_path.exists() and benchmark_path.name == "qa.jsonl":
        fallback = benchmark_path.with_name("qa.example.jsonl")
        if fallback.exists():
            benchmark_path = fallback
    benchmark = load_jsonl(benchmark_path)
    chunks = load_jsonl(args.chunks)
    if not benchmark or not chunks:
        print(f"基准或语料为空：benchmark={len(benchmark)} 条, chunks={len(chunks)} 条")
        print("请先准备 data/benchmark/qa.jsonl 与 data/processed/chunks.jsonl")
        return

    root = ExperimentConfig.from_yaml(args.config) if args.config else ExperimentConfig.from_yaml()
    chain = ablation_chain(root)
    args.out.mkdir(parents=True, exist_ok=True)
    detail_path = args.out / "metrics.jsonl"
    summary_path = args.out / "summary.json"

    summary: dict[str, dict] = {}
    with detail_path.open("w", encoding="utf-8") as fout:
        for name, cfg in chain.items():
            rows = []
            for item in benchmark:
                meta = item.get("metadata") or {}
                year = item.get("year") or meta.get("year")
                company = item.get("company") or meta.get("company") or meta.get("company_name")
                gold = item.get("gold_answer") or item.get("answer") or ""
                start = time.perf_counter()
                result = run_tsa_agent(
                    item["question"],
                    cfg,
                    documents=chunks,
                    question_year=year,
                    company=company,
                )
                latency = time.perf_counter() - start
                docs = result.get("reranked_docs") or result.get("retrieved_docs") or []
                row = {
                    "experiment": name,
                    "id": item.get("id") or item.get("qa_id"),
                    "question": item["question"],
                    "accuracy": proxy_accuracy(result.get("answer", ""), gold),
                    "top5_hit": top_k_hit(result.get("retrieved_docs", []), gold, k=5),
                    "temporal_mismatch": result.get(
                        "temporal_mismatch",
                        temporal_mismatch_rate(docs, year),
                    ),
                    "faithfulness": (
                        result.get("verification", {}).get("faithfulness_score") or None
                    ),
                    "retries": result.get("retry_count", 0),
                    "latency_sec": round(latency, 3),
                }
                rows.append(row)
                fout.write(json.dumps(row, ensure_ascii=False) + "\n")

            def avg(key: str) -> float:
                vals = [r[key] for r in rows if r[key] is not None]
                return round(sum(vals) / len(vals), 4) if vals else 0.0

            summary[name] = {
                "nodes": cfg.tsa_nodes(),
                "n_questions": len(rows),
                "accuracy": avg("accuracy"),
                "top5_hit": avg("top5_hit"),
                "temporal_mismatch": avg("temporal_mismatch"),
                "faithfulness": avg("faithfulness"),
                "avg_latency_sec": avg("latency_sec"),
            }

    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"完成 {len(chain)} 组实验，共 {len(benchmark)} 题")
    print(f"明细: {detail_path}\n汇总: {summary_path}")
    for name, s in summary.items():
        print(
            f"  {name:22s} acc={s['accuracy']:.3f} top5={s['top5_hit']:.3f} "
            f"mismatch={s['temporal_mismatch']:.3f} faith={s['faithfulness']:.3f}"
        )


if __name__ == "__main__":
    main()
