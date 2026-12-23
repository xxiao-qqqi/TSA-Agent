"""TSA-Agent LangGraph 状态图骨架。

图结构：
    START -> normalize_query -> retrieve
      -> [rerank] -> [enrich_financial] -> generate
      -> [reflect]? -> [evaluate]? -> format_answer -> END
    reflect 未通过且未超 max_iterations 时回到 retrieve。

方括号节点由 ExperimentConfig.ablation 开关决定是否进入。
"""
from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from configs.experiment import ExperimentConfig
from src.agents import nodes
from src.agents.state import TSAState


def build_graph(config: ExperimentConfig | None = None) -> Any:
    """按实验配置编译状态图（每次调用返回独立实例）。"""
    cfg = config or ExperimentConfig.from_yaml()
    graph = StateGraph(TSAState)

    graph.add_node("normalize_query", nodes.normalize_query_node)
    graph.add_node("retrieve", nodes.retrieve_node)
    graph.add_node("rerank", nodes.rerank_node)
    graph.add_node("enrich_financial", nodes.enrich_financial_node)
    graph.add_node("generate", nodes.generate_node)
    graph.add_node("reflect", nodes.reflect_node)
    graph.add_node("evaluate", nodes.evaluate_node)
    graph.add_node("format_answer", nodes.format_answer_node)

    graph.add_edge(START, "normalize_query")
    graph.add_edge("normalize_query", "retrieve")

    graph.add_conditional_edges(
        "retrieve",
        nodes.after_retrieve,
        {"rerank": "rerank", "enrich_financial": "enrich_financial", "generate": "generate"},
    )
    graph.add_conditional_edges(
        "rerank",
        nodes.after_rerank,
        {"enrich_financial": "enrich_financial", "generate": "generate"},
    )
    graph.add_edge("enrich_financial", "generate")
    graph.add_conditional_edges(
        "generate",
        nodes.after_generate,
        {"reflect": "reflect", "evaluate": "evaluate", "format_answer": "format_answer"},
    )
    graph.add_conditional_edges(
        "reflect",
        nodes.after_reflect,
        {"retrieve": "retrieve", "evaluate": "evaluate", "format_answer": "format_answer"},
    )
    graph.add_edge("evaluate", "format_answer")
    graph.add_edge("format_answer", END)

    return graph.compile()


def run_agent(
    question: str,
    config: ExperimentConfig | None = None,
    **components: Any,
) -> TSAState:
    """运行一次图调用；组件（documents / dense_scorer / reranker 等）通过 kwargs 注入。"""
    cfg = config or ExperimentConfig.from_yaml()
    configurable: dict[str, Any] = {"experiment_config": cfg, **components}
    return build_graph(cfg).invoke(
        {"question": question},
        config={"configurable": configurable},
    )


__all__ = ["build_graph", "run_agent", "TSAState"]
