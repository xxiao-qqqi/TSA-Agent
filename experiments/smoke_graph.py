"""LangGraph 骨架离线冒烟测试：验证消融开关与条件路由。

运行：
    python experiments/smoke_graph.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from configs.experiment import ExperimentConfig
from src.agents.graph import build_graph, run_agent

SAMPLE_DOCS = [
    {
        "chunk_id": "chunk-001",
        "text": "2024 年度公司实现营业收入 128.6 亿元，同比增长 12.4%，主要来自主营业务产品销量提升。",
        "source": "2024年报.pdf",
        "page": 12,
    },
    {
        "chunk_id": "chunk-002",
        "text": "报告期内研发投入 9.8 亿元，占营业收入比例为 7.6%，较上年提高 0.9 个百分点。",
        "source": "2024年报.pdf",
        "page": 28,
    },
    {
        "chunk_id": "chunk-003",
        "text": "公司拟每 10 股派发现金红利 3.50 元（含税），合计派现约 14.2 亿元。",
        "source": "2024年报.pdf",
        "page": 41,
    },
]

QUESTION = "2024 年营业收入和研发投入分别是多少？"


def main() -> None:
    base = ExperimentConfig.from_yaml()
    print("默认配置:", base.name, "| 启用的节点:", " -> ".join(base.enabled_nodes()))
    print("图结构 (Mermaid):")
    print(build_graph(base).get_graph().draw_mermaid())

    presets = {
        "baseline": base,
        "no_rerank": base.model_copy(
            update={"name": "no_rerank", "ablation": base.ablation.model_copy(update={"use_rerank": False})}
        ),
        "dense_only": base.model_copy(
            update={"name": "dense_only", "ablation": base.ablation.model_copy(update={"use_hybrid_retrieval": False})}
        ),
        "full_ablation_on": base.model_copy(
            update={
                "name": "full_ablation_on",
                "ablation": base.ablation.model_copy(
                    update={
                        "use_query_rewrite": True,
                        "use_reflection": True,
                        "use_evaluation": True,
                        "use_financial_api": True,
                    }
                ),
            }
        ),
        "no_citation": base.model_copy(
            update={"name": "no_citation", "ablation": base.ablation.model_copy(update={"use_citation": False})}
        ),
    }

    for name, cfg in presets.items():
        result = run_agent(QUESTION, cfg, documents=SAMPLE_DOCS)
        print("-" * 60)
        print(f"[{name}] nodes={cfg.enabled_nodes()}")
        print(f"  iteration={result.get('iteration')} retrieval={result.get('meta', {}).get('retrieval_mode')}")
        print(f"  docs={len(result.get('reranked_docs') or result.get('retrieved_docs') or [])}")
        print(f"  citations={len(result.get('citations', []))}")
        print(f"  eval={result.get('eval_result')}")
        print(f"  answer={result.get('answer', '')[:120]}...")
        if name == "no_citation":
            assert "【来源】" not in result["answer"]
        else:
            assert "【来源】" in result["answer"]
        assert result.get("answer")

    # 反思回路：无检索依据时触发二次检索，并在 max_iterations 处收敛
    reflect_cfg = base.model_copy(
        update={
            "name": "reflection_retry",
            "ablation": base.ablation.model_copy(update={"use_reflection": True, "use_evaluation": True}),
        }
    )
    empty_run = run_agent(QUESTION, reflect_cfg, documents=[])
    print("-" * 60)
    print(f"[reflection_retry] iteration={empty_run['iteration']} notes={empty_run['reflection_notes']}")
    assert empty_run["iteration"] == reflect_cfg.max_iterations
    assert empty_run["eval_result"]["mode"] == "offline_proxy"

    print("=" * 60)
    print("SMOKE TEST PASSED")


if __name__ == "__main__":
    main()
