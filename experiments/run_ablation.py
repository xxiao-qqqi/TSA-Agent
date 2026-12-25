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
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from configs.experiment import ExperimentConfig, ablation_chain
from src.db.config import load_dotenv

CITATION_MARK = "\n\n【来源】"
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


def stratified_sample(items: list[dict], limit: int) -> list[dict]:
    """按 (年份, 题型) 分层抽样，保证小样本覆盖各年份与题型。"""
    if limit <= 0 or limit >= len(items):
        return items
    groups: dict[tuple, list[dict]] = {}
    for item in items:
        meta = item.get("metadata") or {}
        key = (meta.get("year"), item.get("question_type", "factual"))
        groups.setdefault(key, []).append(item)
    keys = sorted(groups, key=str)
    picked: list[dict] = []
    # 轮转抽取，先保证每组至少 1 条，再按剩余配额补齐
    while len(picked) < limit:
        added = False
        for key in keys:
            if groups[key] and len(picked) < limit:
                picked.append(groups[key].pop(0))
                added = True
        if not added:
            break
    return picked


def build_dense_scorer(
    chunks: list[dict], model_name: str, device: str, cache_path: Path | None
):
    """用本地 SentenceTransformer 构建真实稠密打分器（结果缓存为 .npy）。"""
    import numpy as np
    from sentence_transformers import SentenceTransformer

    cache = cache_path or Path("outputs/cache") / f"chunks_{model_name.replace('/', '_')}.npy"
    encoder = SentenceTransformer(model_name, device=device)
    if cache.exists():
        emb = np.load(cache)
        if len(emb) != len(chunks):
            raise ValueError(f"嵌入缓存行数 {len(emb)} 与 chunks {len(chunks)} 不一致: {cache}")
    else:
        texts = [str(c.get("text", "")) for c in chunks]
        emb = encoder.encode(
            texts,
            batch_size=64,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        ).astype(np.float16)
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.save(cache, emb)
        print(f"已缓存 {len(chunks)} 条 chunk 嵌入: {cache}")

    id_to_idx = {str(c.get("chunk_id", i)): i for i, c in enumerate(chunks)}

    def scorer(query: str, docs: list[dict]) -> list[float]:
        q = encoder.encode(
            [query], normalize_embeddings=True, convert_to_numpy=True
        )[0].astype(np.float32)
        idxs = [id_to_idx.get(str(d.get("chunk_id", ""))) for d in docs]
        out = np.zeros(len(docs), dtype=np.float32)
        valid = [i for i in idxs if i is not None]
        if valid:
            sims = emb[valid].astype(np.float32) @ q
            pos = 0
            for k, idx in enumerate(idxs):
                if idx is not None:
                    out[k] = sims[pos]
                    pos += 1
        return out.tolist()

    return scorer


def build_cross_encoder_reranker(model_name: str, device: str):
    """用本地 cross-encoder 对候选证据做相关性打分。"""
    from sentence_transformers import CrossEncoder

    model = CrossEncoder(model_name, device=device)

    def scorer(query: str, docs: list[dict]) -> list[float]:
        if not docs:
            return []
        pairs = [(query, str(d.get("text", ""))) for d in docs]
        return [float(x) for x in model.predict(pairs)]

    return scorer


def proxy_accuracy(answer: str, gold: str) -> float:
    # 剔除统一附加的【来源】引用块，避免页码/编号干扰数值命中统计
    answer = answer.split(CITATION_MARK)[0]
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


def save_runs_to_db(
    summary: dict[str, dict],
    chain: dict[str, ExperimentConfig],
    notes: str = "",
) -> int:
    """将消融汇总写入 MySQL experiment_runs 表，供 Mac 端 API 查询。"""
    from src.db import MySQLClient

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    rows = []
    for name, metrics in summary.items():
        cfg = chain[name]
        run_id = f"run_{stamp}_{name}"
        config = {
            "model": cfg.model.model_dump(mode="json"),
            "retrieval": cfg.retrieval.model_dump(mode="json"),
            "ablation": cfg.ablation.model_dump(mode="json"),
        }
        rows.append(
            (
                run_id,
                name,
                json.dumps(config, ensure_ascii=False),
                json.dumps(metrics, ensure_ascii=False),
                notes[:500],
            )
        )
    with MySQLClient() as client:
        client.executemany(
            "INSERT INTO experiment_runs (run_id, experiment, config, metrics, notes) "
            "VALUES (%s, %s, %s, %s, %s)",
            rows,
        )
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="TSA-Agent 逐级消融实验")
    parser.add_argument("--benchmark", type=Path, default=Path("data/benchmark/qa.jsonl"))
    parser.add_argument("--chunks", type=Path, default=Path("data/processed/chunks.jsonl"))
    parser.add_argument("--out", type=Path, default=Path("outputs/ablation"))
    parser.add_argument("--config", type=Path, default=None, help="可选 ExperimentConfig YAML")
    parser.add_argument("--limit", type=int, default=0, help="分层抽样题数（0 = 全部）")
    parser.add_argument("--dense-embeddings", type=Path, default=None, help="chunk 嵌入缓存 .npy 路径")
    parser.add_argument("--embedding-model", type=str, default=None, help="本地稠密模型名")
    parser.add_argument("--reranker", type=str, default=None, help="本地 cross-encoder 重排模型名")
    parser.add_argument("--device", type=str, default=None, help="本地模型设备（默认取配置）")
    parser.add_argument("--save-db", action="store_true", help="将汇总写入 MySQL experiment_runs 表")
    args = parser.parse_args()

    # 从项目 .env 补齐环境变量（不覆盖已有环境变量，便于 CLI 临时覆盖）
    for key, value in load_dotenv(Path(__file__).resolve().parents[1] / ".env").items():
        os.environ.setdefault(key, value)

    benchmark_path = args.benchmark
    if not benchmark_path.exists() and benchmark_path.name == "qa.jsonl":
        fallback = benchmark_path.with_name("qa.example.jsonl")
        if fallback.exists():
            benchmark_path = fallback
    benchmark = stratified_sample(load_jsonl(benchmark_path), args.limit)
    chunks = load_jsonl(args.chunks)
    if not benchmark or not chunks:
        print(f"基准或语料为空：benchmark={len(benchmark)} 条, chunks={len(chunks)} 条")
        print("请先准备 data/benchmark/qa.jsonl 与 data/processed/chunks.jsonl")
        return

    root = ExperimentConfig.from_yaml(args.config) if args.config else ExperimentConfig.from_yaml()
    device = args.device or root.retrieval.device
    components: dict[str, object] = {"documents": chunks}
    if args.embedding_model or args.dense_embeddings:
        emb_model = args.embedding_model or root.retrieval.embedding_model
        components["dense_scorer"] = build_dense_scorer(
            chunks, emb_model, device, args.dense_embeddings
        )
        print(f"稠密通道: {emb_model} @ {device}")
    if args.reranker:
        components["reranker"] = build_cross_encoder_reranker(args.reranker, device)
        print(f"交叉重排: {args.reranker} @ {device}")

    chain = ablation_chain(root)
    args.out.mkdir(parents=True, exist_ok=True)
    print(f"LLM: {root.model.provider} / {root.model.model_name} @ {root.model.base_url}")
    print(f"评测: {len(benchmark)} 题 × {len(chain)} 组消融配置")
    detail_path = args.out / "metrics.jsonl"
    summary_path = args.out / "summary.json"

    summary: dict[str, dict] = {}
    with detail_path.open("w", encoding="utf-8") as fout:
        for name, cfg in chain.items():
            rows = []
            t0 = time.perf_counter()
            print(f"[{name}] 开始 ...", flush=True)
            for idx, item in enumerate(benchmark, 1):
                meta = item.get("metadata") or {}
                year = item.get("year") or meta.get("year")
                company = item.get("company") or meta.get("company") or meta.get("company_name")
                gold = item.get("gold_answer") or item.get("answer") or ""
                start = time.perf_counter()
                result = run_tsa_agent(
                    item["question"],
                    cfg,
                    **components,
                    question_year=year,
                    company=company,
                )
                if idx % 20 == 0 or idx == len(benchmark):
                    print(
                        f"[{name}] {idx}/{len(benchmark)} 用时 {time.perf_counter() - t0:.1f}s",
                        flush=True,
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
                fout.flush()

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
    if args.save_db:
        note = f"{root.model.model_name} | {len(benchmark)}/{len(load_jsonl(args.benchmark))} 题 | {args.out}"
        try:
            saved = save_runs_to_db(summary, chain, note)
            print(f"已写入 MySQL experiment_runs: {saved} 条")
        except Exception as exc:  # noqa: BLE001 - 数据库写入失败不应丢弃实验结果
            print(f"写入 experiment_runs 失败（结果已落盘）: {exc}")
    print(f"完成 {len(chain)} 组实验，共 {len(benchmark)} 题")
    print(f"明细: {detail_path}\n汇总: {summary_path}")
    for name, s in summary.items():
        print(
            f"  {name:22s} acc={s['accuracy']:.3f} top5={s['top5_hit']:.3f} "
            f"mismatch={s['temporal_mismatch']:.3f} faith={s['faithfulness']:.3f}"
        )


if __name__ == "__main__":
    main()
