"""TSA-Agent 核心机制冒烟测试。

运行：
    python experiments/smoke_tsa_graph.py

覆盖：结构感知切块、时效感知重排、逐级消融链条、并行专家检索、核验回查。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from configs.experiment import ExperimentConfig, ablation_chain
from src.agents.tsa_graph import build_tsa_graph, run_tsa_agent
from src.retrieval import (
    naive_chunk,
    parse_annual_report,
    temporal_mismatch_rate,
    time_aware_rerank,
)

REPORT_TEXT = """
第一节 释义
在本报告中，除非另有说明，下列简称具有如下含义。

第三节 经营情况讨论与分析
一、主营业务分析
2024 年度公司实现营业收入 128.6 亿元，同比增长 12.4%，主要来自主营业务产品销量提升。
报告期内研发投入 9.8 亿元，占营业收入比例为 7.6%。

四、主要客户及供应商情况
2024 年前五大供应商采购额占比 35.4%，较上年下降 6.7 个百分点，供应链集中度风险缓解。
"""

SAMPLE_DOCS = [
    {
        "chunk_id": "c-2022-fin",
        "text": "2022 年度公司实现营业收入 95.2 亿元，前五大供应商采购占比 48.7%。",
        "company": "示例科技公司",
        "year": 2022,
        "doc_type": "annual_report",
        "section": "经营情况讨论与分析",
        "source": "2022年报.pdf",
        "page": 12,
    },
    {
        "chunk_id": "c-2023-fin",
        "text": "2023 年度公司实现营业收入 112.4 亿元，前五大供应商采购占比 42.1%。",
        "company": "示例科技公司",
        "year": 2023,
        "doc_type": "annual_report",
        "section": "经营情况讨论与分析",
        "source": "2023年报.pdf",
        "page": 12,
    },
    {
        "chunk_id": "c-2024-fin",
        "text": "2024 年度公司实现营业收入 128.6 亿元，前五大供应商采购占比 35.4%，研发投入 9.8 亿元。",
        "company": "示例科技公司",
        "year": 2024,
        "doc_type": "annual_report",
        "section": "经营情况讨论与分析",
        "source": "2024年报.pdf",
        "page": 12,
    },
    {
        "chunk_id": "c-2024-chain",
        "text": "2024 年公司上游主要供应商为 A 公司与 B 公司，供应链集中度较上年下降。",
        "company": "示例科技公司",
        "year": 2024,
        "doc_type": "chain",
        "section": "主要客户及供应商情况",
        "source": "2024年报.pdf",
        "page": 28,
    },
    {
        "chunk_id": "c-2024-viol",
        "text": "2024 年公司因信息披露不及时被监管警示，涉及金额 0.3 亿元。",
        "company": "示例科技公司",
        "year": 2024,
        "doc_type": "violation",
        "section": "重要事项",
        "source": "2024年违规公告.pdf",
        "page": 3,
    },
]

QUESTION = "示例科技公司 2024 年的营业收入和前五大供应商采购占比分别是多少？"


def test_struct_chunk() -> None:
    chunks = parse_annual_report(REPORT_TEXT, company="示例科技公司", year=2024)
    assert chunks, "结构切块结果为空"
    assert all(c["company"] == "示例科技公司" and c["year"] == 2024 for c in chunks)
    assert any("经营情况讨论与分析" in c["section"] for c in chunks)
    plain = naive_chunk(REPORT_TEXT)
    assert plain and not plain[0].get("section")
    print(f"[OK] 结构感知切块: {len(chunks)} 块, 章节={sorted({c['section'] for c in chunks})}")


def test_temporal_rerank() -> None:
    ranked = time_aware_rerank(QUESTION, SAMPLE_DOCS, question_year=2024, lam=0.5, top_k=5)
    assert ranked[0]["year"] == 2024, f"时效重排未把 2024 年证据排到首位: {ranked[0]}"
    by_id = {d["chunk_id"]: d for d in ranked}
    assert by_id["c-2023-fin"]["final_score"] > by_id["c-2022-fin"]["final_score"]
    assert by_id["c-2022-fin"]["time_score"] < by_id["c-2024-fin"]["time_score"]
    rate = temporal_mismatch_rate(ranked, question_year=2024)
    assert 0.0 <= rate <= 1.0
    print(
        "[OK] 时效感知重排: top1=",
        ranked[0]["chunk_id"],
        "final_score=",
        ranked[0]["final_score"],
        "错配率=",
        rate,
    )


def test_ablation_chain() -> None:
    chain = ablation_chain()
    assert len(chain) == 7
    for name, cfg in chain.items():
        result = run_tsa_agent(QUESTION, cfg, documents=SAMPLE_DOCS)
        assert result.get("answer"), f"{name} 无答案"
        assert result.get("retrieved_docs"), f"{name} 无检索证据"
        assert "【来源】" in result["answer"], f"{name} 缺少引用"
        if cfg.ablation.use_temporal_rerank:
            assert result.get("temporal_mismatch") is not None, f"{name} 未计算时效错配率"
        if cfg.ablation.use_verifier:
            assert result.get("verification"), f"{name} 未输出核验结果"
        print(
            f"[OK] {name:22s} nodes={len(cfg.tsa_nodes())} "
            f"docs={len(result.get('reranked_docs') or result.get('retrieved_docs'))} "
            f"verdict={result.get('verification', {}).get('faithfulness_score', '-')}"
        )


def test_verification_retry() -> None:
    cfg = ablation_chain()["full_tsa_agent"].model_copy(update={"max_retries": 2})
    always_fail = lambda _prompt: json.dumps(
        {"faithfulness_score": 0.2, "issues": ["模拟核验不通过"]}, ensure_ascii=False
    )
    result = run_tsa_agent(QUESTION, cfg, documents=SAMPLE_DOCS, verifier_llm=always_fail)
    assert result["retry_count"] == cfg.max_retries, f"回查次数不符: {result['retry_count']}"
    assert result["meta"]["verification_retry"] == cfg.max_retries
    print(f"[OK] 核验回查收敛: retry_count={result['retry_count']} (上限 {cfg.max_retries})")


def main() -> None:
    base = ExperimentConfig.from_yaml()
    print("图结构 (Mermaid):")
    print(build_tsa_graph(ablation_chain()["full_tsa_agent"]).get_graph().draw_mermaid())
    print("-" * 60)
    print("默认配置节点:", " -> ".join(base.enabled_nodes()))
    test_struct_chunk()
    test_temporal_rerank()
    test_ablation_chain()
    test_verification_retry()
    print("=" * 60)
    print("TSA CORE SMOKE TEST PASSED")


if __name__ == "__main__":
    main()
