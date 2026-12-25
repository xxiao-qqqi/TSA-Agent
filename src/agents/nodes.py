"""LangGraph 节点实现（可运行骨架）。

外部组件（向量库 / 重排模型 / LLM / 财务 API / 评估器）通过
`config["configurable"]` 注入，默认全部使用离线可运行的占位实现，
保证在没有 API Key、没有向量库的情况下也能跑通整张图。
"""
import math
import re
from collections import Counter
from functools import lru_cache
from typing import Any, Callable

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END

from configs.experiment import ExperimentConfig
from src.agents.state import Document, TSAState

Configurable = dict[str, Any]


def _ctx(config: RunnableConfig | None) -> tuple[ExperimentConfig, Configurable]:
    configurable = (config or {}).get("configurable", {}) or {}
    cfg = configurable.get("experiment_config")
    if not isinstance(cfg, ExperimentConfig):
        cfg = ExperimentConfig.from_yaml()
    return cfg, configurable


@lru_cache(maxsize=100000)
def _tokenize(text: str) -> list[str]:
    """中文分词（jieba 不可用时退化为字/词元切分）；缓存避免逐题重复分词。"""
    try:
        import jieba

        return [t for t in jieba.lcut(text.lower()) if t.strip()]
    except ImportError:
        return re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", text.lower())


def _to_documents(raw: list[Any]) -> list[Document]:
    docs: list[Document] = []
    for i, item in enumerate(raw):
        d = dict(item)
        d.setdefault("chunk_id", f"chunk-{i:03d}")
        d.setdefault("source", "unknown")
        d.setdefault("page", None)
        docs.append(d)  # type: ignore[arg-type]
    return docs


def _bm25_scores(query: str, docs: list[Document]) -> list[float]:
    """轻量 BM25 词法打分，作为混合检索的稀疏通道占位实现。"""
    if not docs:
        return []
    q_tokens = _tokenize(query)
    doc_tokens = [_tokenize(d.get("text", "")) for d in docs]
    n = len(docs)
    avg_len = sum(len(t) for t in doc_tokens) / n or 1.0
    df = Counter()
    for toks in doc_tokens:
        for t in set(toks):
            df[t] += 1
    k1, b = 1.5, 0.75
    scores = []
    for toks in doc_tokens:
        tf = Counter(toks)
        dl = len(toks) or 1
        s = 0.0
        for t in q_tokens:
            if t not in tf:
                continue
            idf = math.log(1.0 + (n - df[t] + 0.5) / (df[t] + 0.5))
            denom = tf[t] + k1 * (1 - b + b * dl / avg_len)
            s += idf * (tf[t] * (k1 + 1)) / denom
        scores.append(s)
    return scores


def _normalize(scores: list[float]) -> list[float]:
    hi = max(scores) if scores else 0.0
    return [s / hi for s in scores] if hi > 0 else [0.0] * len(scores)


def _default_dense_scores(query: str, docs: list[Document]) -> list[float]:
    """稠密通道占位打分；接入 bge + Chroma 后由 dense_scorer 覆盖。"""
    q_hash = sum(ord(c) for c in query)
    return [((q_hash + sum(ord(c) for c in d.get("text", ""))) % 97) / 97.0 for d in docs]


_LLM_CACHE: dict[tuple, Any] = {}


def _llm(cfg: ExperimentConfig):
    """按配置惰性创建并复用 ChatOpenAI（兼容 dashscope / SiliconFlow 等 OpenAI 协议）。"""
    import os

    from langchain_openai import ChatOpenAI

    api_key = os.getenv(cfg.model.api_key_env)
    if not api_key:
        raise RuntimeError(f"未设置环境变量 {cfg.model.api_key_env}")
    base_url = cfg.model.base_url or (
        "https://dashscope.aliyuncs.com/compatible-mode/v1"
        if cfg.model.provider == "dashscope"
        else None
    )
    cache_key = (
        cfg.model.model_name,
        cfg.model.temperature,
        cfg.model.max_tokens,
        base_url,
        api_key,
    )
    if cache_key not in _LLM_CACHE:
        kwargs: dict[str, Any] = {
            "model": cfg.model.model_name,
            "temperature": cfg.model.temperature,
            "max_tokens": cfg.model.max_tokens,
            "api_key": api_key,
            "timeout": 120,
        }
        if base_url:
            kwargs["base_url"] = base_url
        _LLM_CACHE[cache_key] = ChatOpenAI(**kwargs)
    return _LLM_CACHE[cache_key]


# --------------------------------------------------------------------------- #
# 节点
# --------------------------------------------------------------------------- #


def normalize_query_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """规范化 / 可选改写用户问题。"""
    cfg, configurable = _ctx(config)
    question = (state.get("question") or "").strip()
    if not cfg.ablation.use_query_rewrite:
        return {"rewritten_query": question, "iteration": 0, "meta": {"query_rewritten": False}}

    rewriter: Callable[[str], str] | None = configurable.get("query_rewriter")
    if rewriter is not None:
        rewritten = rewriter(question)
    elif cfg.model.provider != "mock":
        prompt = "请把下面的问题改写为更适合年报检索的查询语句，只输出改写后的问题：\n{question}"
        rewritten = _llm(cfg).invoke(prompt.format(question=question)).content.strip()
    else:
        # 离线占位：去空白、去重标点；接入 LLM 后由上面的分支替换
        rewritten = re.sub(r"\s+", " ", question).strip("。？?！! ")

    return {"rewritten_query": rewritten or question, "meta": {"query_rewritten": True}}


def retrieve_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """按消融开关执行稠密 / 混合检索。"""
    cfg, configurable = _ctx(config)
    query = state.get("rewritten_query") or state.get("question") or ""
    docs = _to_documents(configurable.get("documents", []))

    dense_scorer: Callable[[str, list[Document]], list[float]] = configurable.get(
        "dense_scorer", _default_dense_scores
    )
    dense = _normalize(dense_scorer(query, docs))
    lexical = _normalize(_bm25_scores(query, docs))

    w = cfg.retrieval.bm25_weight if cfg.ablation.use_hybrid_retrieval else 0.0
    fused = [(1 - w) * d + w * l for d, l in zip(dense, lexical)]

    scored = []
    for doc, ds, ls, fs in zip(docs, dense, lexical, fused):
        item = dict(doc)
        item.update({"dense_score": ds, "lexical_score": ls, "score": fs})
        scored.append(item)  # type: ignore[arg-type]
    scored.sort(key=lambda d: d["score"], reverse=True)

    return {
        "retrieved_docs": scored[: cfg.retrieval.top_k],
        "iteration": state.get("iteration", 0) + 1,
        "meta": {
            "retrieval_mode": "hybrid" if cfg.ablation.use_hybrid_retrieval else "dense_only",
            "candidate_count": len(docs),
        },
    }


def rerank_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """可选重排：默认用词法命中加权，可注入 cross-encoder / rerank 模型。"""
    cfg, configurable = _ctx(config)
    docs = state.get("retrieved_docs", [])
    query = state.get("rewritten_query") or state.get("question") or ""
    reranker: Callable[[str, list[Document]], list[float]] | None = configurable.get("reranker")

    if reranker is not None:
        scores = _normalize(reranker(query, docs))
        ranked = []
        for doc, s in zip(docs, scores):
            item = dict(doc)
            item["score"] = s
            ranked.append(item)  # type: ignore[arg-type]
        ranked.sort(key=lambda d: d["score"], reverse=True)
    else:
        ranked = sorted(docs, key=lambda d: d["score"], reverse=True)

    return {"reranked_docs": ranked[: cfg.retrieval.rerank_top_k], "meta": {"reranked": True}}


def enrich_financial_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """可选结构化财务数据补充（tushare / akshare）。"""
    _, configurable = _ctx(config)
    fetcher: Callable[[str], dict[str, Any]] | None = configurable.get("financial_fetcher")
    if fetcher is None:
        return {"financial_context": {}, "meta": {"financial_api": "not_configured"}}
    try:
        return {"financial_context": fetcher(state.get("question", "")), "meta": {"financial_api": "ok"}}
    except Exception as exc:  # noqa: BLE001 - 外部数据失败不应中断主链路
        return {
            "financial_context": {},
            "errors": [f"financial_api_error: {exc}"],
            "meta": {"financial_api": "failed"},
        }


def generate_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """基于检索上下文生成答案；mock 模式生成可复现的抽取式答案。"""
    cfg, _ = _ctx(config)
    docs = state.get("reranked_docs") or state.get("retrieved_docs") or []
    context = "\n\n".join(f"[{d.get('chunk_id')}] {d.get('text', '')}" for d in docs)
    question = state.get("question", "")

    if cfg.model.provider == "mock":
        q_tokens = set(_tokenize(question))
        lines = [d.get("text", "") for d in docs if d.get("text")]
        lines.sort(key=lambda t: len(q_tokens & set(_tokenize(t))), reverse=True)
        answer = "；".join(lines[:2]) if lines else "（无检索上下文，无法作答）"
        if cfg.ablation.use_citation:
            answer = f"根据检索到的资料：{answer}"
    else:
        system = (
            "你是 TSA-Agent，基于给定资料严谨回答年报与财务相关问题，不要编造数据。"
            "答案简洁，直接给出关键数值与结论（不超过 200 字），不要复述整段资料。"
        )
        user = f"问题：{question}\n\n资料：\n{context}\n\n财务数据：{state.get('financial_context', {})}"
        answer = _llm(cfg).invoke([SystemMessage(content=system), HumanMessage(content=user)]).content

    citations = [
        f"{d.get('source', 'unknown')}#{d.get('page') or '-'}:{d.get('chunk_id', '?')}"
        for d in docs
    ]
    return {"answer": answer, "citations": citations}


def reflect_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """答案自检：检查是否有内容支撑与引用，必要时触发二次检索。"""
    cfg, _ = _ctx(config)
    answer = state.get("answer", "")
    docs = state.get("reranked_docs") or state.get("retrieved_docs") or []
    notes: list[str] = []

    if not answer or "无检索上下文" in answer:
        notes.append("答案缺少检索依据，需要重新检索")
    if cfg.ablation.use_citation and not state.get("citations"):
        notes.append("缺少来源引用")
    corpus = " ".join(d.get("text", "") for d in docs)
    overlap = len(set(_tokenize(answer)) & set(_tokenize(corpus)))
    if overlap < 2:
        notes.append("答案与检索片段词面重合度过低")

    needs_retry = bool(notes) and state.get("iteration", 0) < cfg.max_iterations
    return {
        "reflection_notes": notes,
        "meta": {
            "reflection_passed": not notes,
            "retry": needs_retry,
            "grounding_overlap": overlap,
        },
    }


def evaluate_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """评估节点：默认离线代理指标，可注入 ragas 等 LLM 评估器。"""
    _, configurable = _ctx(config)
    evaluator: Callable[[TSAState], dict[str, Any]] | None = configurable.get("evaluator")
    if evaluator is not None:
        return {"eval_result": evaluator(state)}

    question = state.get("question", "")
    answer = state.get("answer", "")
    docs = state.get("reranked_docs") or state.get("retrieved_docs") or []
    corpus = set(_tokenize(" ".join(d.get("text", "") for d in docs)))
    q_tokens = set(_tokenize(question)) - {"的", "了", "是", "在", "吗", "？"}
    a_tokens = set(_tokenize(answer))

    def recall(tokens: set[str]) -> float:
        return round(len(tokens & corpus) / len(tokens), 4) if tokens else 0.0

    return {
        "eval_result": {
            "mode": "offline_proxy",
            "question_coverage": recall(q_tokens),
            "answer_grounding": recall(a_tokens),
            "citation_count": len(state.get("citations", [])),
            "doc_count": len(docs),
        }
    }


def format_answer_node(state: TSAState, config: RunnableConfig = None) -> dict[str, Any]:
    """统一输出格式，按开关附加来源引用。"""
    cfg, _ = _ctx(config)
    answer = state.get("answer", "")
    if cfg.ablation.use_citation and state.get("citations"):
        refs = "\n".join(f"- {c}" for c in state["citations"])
        answer = f"{answer}\n\n【来源】\n{refs}"
    return {"answer": answer}


# --------------------------------------------------------------------------- #
# 条件路由（由消融开关驱动）
# --------------------------------------------------------------------------- #


def after_retrieve(state: TSAState, config: RunnableConfig = None) -> str:
    cfg, _ = _ctx(config)
    return "rerank" if cfg.ablation.use_rerank else ("enrich_financial" if cfg.ablation.use_financial_api else "generate")


def after_rerank(state: TSAState, config: RunnableConfig = None) -> str:
    cfg, _ = _ctx(config)
    return "enrich_financial" if cfg.ablation.use_financial_api else "generate"


def after_generate(state: TSAState, config: RunnableConfig = None) -> str:
    cfg, _ = _ctx(config)
    if cfg.ablation.use_reflection:
        return "reflect"
    if cfg.ablation.use_evaluation:
        return "evaluate"
    return "format_answer"


def after_reflect(state: TSAState, config: RunnableConfig = None) -> str:
    cfg, _ = _ctx(config)
    meta = state.get("meta", {})
    if meta.get("retry") and state.get("iteration", 0) < cfg.max_iterations:
        return "retrieve"
    if cfg.ablation.use_evaluation:
        return "evaluate"
    return "format_answer"


def after_evaluate(_state: TSAState, _config: RunnableConfig = None) -> str:
    return "format_answer"


__all__ = [
    "normalize_query_node",
    "retrieve_node",
    "rerank_node",
    "enrich_financial_node",
    "generate_node",
    "reflect_node",
    "evaluate_node",
    "format_answer_node",
    "after_retrieve",
    "after_rerank",
    "after_generate",
    "after_reflect",
    "after_evaluate",
    "END",
]
