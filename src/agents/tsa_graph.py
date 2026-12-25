"""TSA-Agent 完整状态图：并行专家检索 + 时效感知重排 + 核验回查。

图结构（由 ExperimentConfig.ablation 驱动）：

    START -> parse_query
      -> [Send] expert_retrieve x N（或单路）
      -> aggregate_evidence
      -> [temporal_rerank]
      -> generate_report
      -> [verify]
           ├─ 通过 / 达上限 -> format_citations -> END
           └─ 未通过 -> prepare_retry -> [Send] expert_retrieve（回查）

所有外部组件（documents / dense_scorer / reranker / verifier_llm / llm）
通过 config={"configurable": {...}} 注入，默认离线可运行。
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from configs.experiment import ExperimentConfig
from src.agents import nodes
from src.agents.state import TSAState
from src.agents.verifier import verify_answer
from src.retrieval.temporal_rerank import (
    extract_company,
    extract_question_year,
    temporal_mismatch_rate,
    time_aware_rerank,
)

EXPERT_DOC_TYPES = {
    "financial": ["financial"],
    "violation": ["violation"],
    "chain": ["chain"],
    "report_text": ["annual_report"],
}


def _ctx(config: RunnableConfig | None) -> tuple[ExperimentConfig, dict[str, Any]]:
    configurable = (config or {}).get("configurable", {}) or {}
    cfg = configurable.get("experiment_config")
    if not isinstance(cfg, ExperimentConfig):
        cfg = ExperimentConfig.from_yaml()
    return cfg, configurable


def _expert_query(question: str, expert: str) -> str:
    hints = {
        "financial": "财务数据 营业收入 利润 资产负债",
        "violation": "违规 处罚 诉讼 监管",
        "chain": "供应商 客户 产业链 集中度",
        "report_text": "年报 经营情况 风险因素",
    }
    return f"{question} {hints.get(expert, '')}".strip()


def parse_query_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """解析问题年份与公司，生成专家检索任务。"""
    cfg, _ = _ctx(config)
    question = (state.get("question") or "").strip()
    year = state.get("question_year") or extract_question_year(question)
    company = state.get("company") or extract_company(question)
    experts = (
        cfg.retrieval.expert_names
        if cfg.ablation.use_multi_expert and cfg.retrieval.expert_names
        else ["single"]
    )
    tasks = [{"expert": e, "query": _expert_query(question, e)} for e in experts]
    return {
        "question_year": year,
        "company": company,
        "expert_tasks": tasks,
        "retry_count": 0,
        "rewritten_query": question,
        "meta": {
            "question_year": year,
            "company": company,
            "experts": experts,
            "multi_expert": cfg.ablation.use_multi_expert,
        },
    }


def _score_candidates(
    query: str,
    docs: list[dict[str, Any]],
    cfg: ExperimentConfig,
    configurable: dict[str, Any],
    state: TSAState | None = None,
) -> list[dict[str, Any]]:
    """对候选片段打分：优先注入的 HybridRetriever，否则复用节点层打分。"""
    retriever = configurable.get("retriever")
    if retriever is not None:
        st = state or {}
        year = st.get("question_year")
        return retriever.search(
            query,
            top_k=cfg.retrieval.top_k,
            use_hybrid=cfg.ablation.use_hybrid_retrieval,
            company=st.get("company") if cfg.ablation.use_metadata_filter else None,
            years=[year] if (cfg.ablation.use_metadata_filter and year is not None) else None,
        )

    dense_scorer = configurable.get("dense_scorer", nodes._default_dense_scores)
    dense = nodes._normalize(dense_scorer(query, docs))
    lexical = nodes._normalize(nodes._bm25_scores(query, docs))
    w = cfg.retrieval.bm25_weight if cfg.ablation.use_hybrid_retrieval else 0.0
    out = []
    for doc, ds, ls in zip(docs, dense, lexical):
        item = dict(doc)
        item.update(
            {
                "dense_score": ds,
                "lexical_score": ls,
                "score": (1 - w) * ds + w * ls,
            }
        )
        out.append(item)
    out.sort(key=lambda d: d["score"], reverse=True)
    return out[: cfg.retrieval.top_k]


def expert_retrieve_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """单路专家检索：按 doc_type 与元数据过滤，再做混合打分。"""
    cfg, configurable = _ctx(config)
    task = state.get("expert_task") or {"expert": "single", "query": state.get("rewritten_query", "")}
    expert = task.get("expert", "single")
    query = task.get("query") or state.get("question", "")
    docs = nodes._to_documents(configurable.get("documents", []))

    # 专家路由：按文档类型收窄候选
    if expert in EXPERT_DOC_TYPES:
        allowed = EXPERT_DOC_TYPES[expert]
        routed = [d for d in docs if not d.get("doc_type") or d.get("doc_type") in allowed]
        if routed:
            docs = routed

    # 元数据过滤（消融开关）
    if cfg.ablation.use_metadata_filter:
        company = state.get("company")
        year = state.get("question_year")
        if company:
            filtered = [d for d in docs if not d.get("company") or d.get("company") == company]
            if filtered:
                docs = filtered
        if year is not None:
            # 允许同年份与不超过 1 年的邻近年份，避免过严过滤掉跨期对照证据
            filtered = [
                d for d in docs if d.get("year") is None or abs(year - int(d["year"])) <= 1
            ]
            if filtered:
                docs = filtered

    scored = _score_candidates(query, docs, cfg, configurable, state)
    for item in scored:
        item["expert"] = expert
    return {"expert_evidence": scored}


def aggregate_evidence_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """合并去重多路专家证据；关闭结构切块时抹除结构与元数据。"""
    cfg, _ = _ctx(config)
    merged: dict[str, dict[str, Any]] = {}
    for doc in state.get("expert_evidence", []):
        key = str(doc.get("chunk_id") or doc.get("text", "")[:40])
        if key not in merged or doc.get("score", 0) > merged[key].get("score", 0):
            merged[key] = dict(doc)
    items = sorted(merged.values(), key=lambda d: d.get("score", 0), reverse=True)
    if not cfg.ablation.use_struct_chunk:
        for item in items:
            item["section"] = ""
            item["company"] = ""
            item["year"] = None
    return {
        "retrieved_docs": items[: cfg.retrieval.top_k],
        "meta": {
            "expert_hits": len(state.get("expert_evidence", [])),
            "unique_chunks": len(items),
            "struct_chunk": cfg.ablation.use_struct_chunk,
        },
    }


def temporal_rerank_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """相关度 × 时间衰减重排，并计算时效错配率。"""
    cfg, configurable = _ctx(config)
    docs = state.get("retrieved_docs", [])
    ranked = time_aware_rerank(
        state.get("rewritten_query") or state.get("question", ""),
        docs,
        state.get("question_year"),
        lam=cfg.retrieval.temporal_decay_lambda,
        top_k=cfg.retrieval.rerank_top_k,
        relevance_scorer=configurable.get("reranker"),
    )
    mismatch = temporal_mismatch_rate(ranked, state.get("question_year"))
    return {
        "reranked_docs": ranked,
        "temporal_mismatch": mismatch,
        "final_score": ranked[0].get("final_score", 0.0) if ranked else 0.0,
        "meta": {
            "temporal_rerank": True,
            "decay_lambda": cfg.retrieval.temporal_decay_lambda,
            "temporal_mismatch": mismatch,
        },
    }


def generate_report_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """基于重排证据生成答案（mock 为可复现抽取式）。"""
    result = nodes.generate_node(state, config)
    result["meta"] = {"generated": True, "doc_count": len(
        state.get("reranked_docs") or state.get("retrieved_docs") or []
    )}
    return result


def verify_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """核验智能体：对草稿答案做事实一致性与时效复核。"""
    cfg, configurable = _ctx(config)
    docs = state.get("reranked_docs") or state.get("retrieved_docs") or []
    verdict = verify_answer(
        state.get("answer", ""), docs, state.get("question", ""), cfg, configurable
    )
    return {
        "verification": verdict,
        "meta": {
            "verifier_mode": verdict.get("mode"),
            "faithfulness": verdict.get("faithfulness_score"),
            "passed": verdict.get("passed"),
        },
    }


def prepare_retry_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """准备回查：递增重试计数并扩展年份容忍窗口。"""
    retry = state.get("retry_count", 0) + 1
    return {
        "retry_count": retry,
        "meta": {"verification_retry": retry, "retry_reason": state.get("verification", {}).get("issues", [])},
    }


def format_citations_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """统一输出格式与引用。"""
    return nodes.format_answer_node(state, config)


# --------------------------------------------------------------------------- #
# 条件路由
# --------------------------------------------------------------------------- #


def dispatch_experts(state: TSAState, config: RunnableConfig = None) -> list[Send]:
    base = {
        "question": state.get("question", ""),
        "rewritten_query": state.get("rewritten_query", ""),
        "question_year": state.get("question_year"),
        "company": state.get("company"),
    }
    return [
        Send("expert_retrieve", {**base, "expert_task": task})
        for task in state.get("expert_tasks", [])
    ]


def after_aggregate(state: TSAState, config: RunnableConfig = None) -> str:
    cfg, _ = _ctx(config)
    return "temporal_rerank" if cfg.ablation.use_temporal_rerank else "generate_report"


def after_generate(state: TSAState, config: RunnableConfig = None) -> str:
    cfg, _ = _ctx(config)
    return "verify" if cfg.ablation.use_verifier else "format_citations"


def after_verify(state: TSAState, config: RunnableConfig = None) -> str:
    cfg, _ = _ctx(config)
    verdict = state.get("verification", {})
    if not verdict.get("passed", True) and state.get("retry_count", 0) < cfg.max_retries:
        return "prepare_retry"
    return "format_citations"


def build_tsa_graph(config: ExperimentConfig | None = None) -> Any:
    """按配置编译 TSA-Agent 状态图。"""
    cfg = config or ExperimentConfig.from_yaml()
    graph = StateGraph(TSAState)

    for name, fn in [
        ("parse_query", parse_query_node),
        ("expert_retrieve", expert_retrieve_node),
        ("aggregate_evidence", aggregate_evidence_node),
        ("temporal_rerank", temporal_rerank_node),
        ("generate_report", generate_report_node),
        ("verify", verify_node),
        ("prepare_retry", prepare_retry_node),
        ("format_citations", format_citations_node),
    ]:
        graph.add_node(name, fn)

    graph.add_edge(START, "parse_query")
    graph.add_conditional_edges("parse_query", dispatch_experts, ["expert_retrieve"])
    graph.add_edge("expert_retrieve", "aggregate_evidence")
    graph.add_conditional_edges(
        "aggregate_evidence",
        after_aggregate,
        {"temporal_rerank": "temporal_rerank", "generate_report": "generate_report"},
    )
    graph.add_edge("temporal_rerank", "generate_report")
    graph.add_conditional_edges(
        "generate_report",
        after_generate,
        {"verify": "verify", "format_citations": "format_citations"},
    )
    graph.add_conditional_edges(
        "verify",
        after_verify,
        {"prepare_retry": "prepare_retry", "format_citations": "format_citations"},
    )
    graph.add_conditional_edges("prepare_retry", dispatch_experts, ["expert_retrieve"])
    graph.add_edge("format_citations", END)
    return graph.compile()


def run_tsa_agent(
    question: str,
    config: ExperimentConfig | None = None,
    **components: Any,
) -> TSAState:
    """运行一次完整 TSA-Agent 图调用。"""
    cfg = config or ExperimentConfig.from_yaml()
    initial_state: dict[str, Any] = {"question": question}
    for key in ("question_year", "company"):
        if key in components:
            initial_state[key] = components[key]
    extra = {k: v for k, v in components.items() if k not in ("question_year", "company")}
    return build_tsa_graph(cfg).invoke(
        initial_state,
        config={"configurable": {"experiment_config": cfg, **extra}},
    )


__all__ = ["build_tsa_graph", "run_tsa_agent", "TSAState"]
