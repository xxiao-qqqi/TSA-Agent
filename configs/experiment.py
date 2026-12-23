"""实验配置与消融开关（Ablation Switches）。

所有模块开关集中在此，图结构会根据开关动态跳过对应节点，
方便用同一套代码跑 baseline / ablation 对照实验。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

DEFAULT_CONFIG_PATH = Path(__file__).with_name("experiment.yaml")


class ModelConfig(BaseModel):
    """LLM 配置；provider=mock 时离线可跑，不依赖 API Key。"""

    provider: Literal["mock", "openai", "dashscope"] = "mock"
    model_name: str = "qwen-plus"
    temperature: float = Field(0.0, ge=0.0, le=2.0)
    max_tokens: int = Field(2048, gt=0)
    api_key_env: str = "DASHSCOPE_API_KEY"
    base_url: str | None = None


DEFAULT_EXPERTS = ["financial", "violation", "chain", "report_text"]


class RetrievalConfig(BaseModel):
    """切分、向量检索与混合检索参数。"""

    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    device: str = "cuda"
    chunk_size: int = Field(800, gt=0)
    chunk_overlap: int = Field(120, ge=0)
    top_k: int = Field(8, gt=0)
    bm25_weight: float = Field(0.5, ge=0.0, le=1.0)
    rerank_top_k: int = Field(4, gt=0)
    vector_collection: str = "tsa_annual_reports"
    temporal_decay_lambda: float = Field(0.35, ge=0.0)  # 时间衰减系数 lambda
    expert_names: list[str] = Field(default_factory=lambda: list(DEFAULT_EXPERTS))
    reranker_model: str = "BAAI/bge-reranker-large"


class AblationConfig(BaseModel):
    """消融实验开关：关闭某模块即跳过对应图节点。"""

    use_query_rewrite: bool = False
    use_hybrid_retrieval: bool = True  # False = 仅稠密向量通道
    use_rerank: bool = True
    use_financial_api: bool = False  # tushare / akshare 结构化财务数据补充
    use_reflection: bool = False  # 答案自检与二次检索
    use_citation: bool = True  # 强制附带来源引用
    use_evaluation: bool = False  # 评估节点（可接入 ragas）
    # TSA-Agent 方法核心开关
    use_struct_chunk: bool = True  # RQ1 结构感知切块 + 元数据
    use_metadata_filter: bool = True  # 公司/年份/类型元数据过滤
    use_temporal_rerank: bool = True  # RQ2 相关度 × 时间衰减
    use_verifier: bool = True  # RQ3 核验智能体交叉复核
    use_multi_expert: bool = True  # RQ3 并行专家检索 vs 单智能体基线


class ExperimentConfig(BaseModel):
    """单次实验的完整配置。"""

    name: str = "baseline"
    seed: int = 42
    max_iterations: int = Field(2, ge=1, le=10)
    max_retries: int = Field(2, ge=0, le=5)  # 核验失败回查上限
    verifier_threshold: float = Field(0.75, ge=0.0, le=1.0)
    model: ModelConfig = Field(default_factory=ModelConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    ablation: AblationConfig = Field(default_factory=AblationConfig)
    tags: list[str] = Field(default_factory=list)

    @classmethod
    def from_yaml(cls, path: str | Path = DEFAULT_CONFIG_PATH) -> "ExperimentConfig":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls.model_validate(raw)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExperimentConfig":
        return cls.model_validate(data)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def save_yaml(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            yaml.safe_dump(self.to_dict(), allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def ablation_summary(self) -> dict[str, bool]:
        return self.ablation.model_dump()

    def enabled_nodes(self) -> list[str]:
        """返回当前开关下会执行的节点名，便于日志与实验记录。"""
        a = self.ablation
        nodes = ["normalize_query", "retrieve"]
        if a.use_rerank:
            nodes.append("rerank")
        if a.use_financial_api:
            nodes.append("enrich_financial")
        nodes.append("generate")
        if a.use_reflection:
            nodes.append("reflect")
        if a.use_evaluation:
            nodes.append("evaluate")
        nodes.append("format_answer")
        return nodes

    def tsa_nodes(self) -> list[str]:
        """返回 TSA-Agent 完整状态图在当前开关下会执行的节点。"""
        a = self.ablation
        nodes = ["parse_query"]
        nodes.append("expert_retrieve" if a.use_multi_expert else "retrieve")
        nodes.append("aggregate_evidence")
        if a.use_temporal_rerank:
            nodes.append("temporal_rerank")
        if a.use_verifier:
            nodes.append("verify")
        nodes.append("generate_report")
        nodes.append("format_citations")
        return nodes


def ablation_chain(base: ExperimentConfig | None = None) -> dict[str, ExperimentConfig]:
    """论文逐级叠加消融链条 + 单智能体对照基线。

    链条：Naive RAG -> +元数据 -> +结构切块 -> +混合检索 -> +时效重排
         -> 完整 TSA-Agent（多智能体核验）；另有单智能体对照。
    """
    root = base or ExperimentConfig.from_yaml()
    off = AblationConfig(
        use_query_rewrite=False,
        use_hybrid_retrieval=False,
        use_rerank=False,
        use_financial_api=False,
        use_reflection=False,
        use_citation=True,
        use_evaluation=False,
        use_struct_chunk=False,
        use_metadata_filter=False,
        use_temporal_rerank=False,
        use_verifier=False,
        use_multi_expert=False,
    )

    def make(name: str, **switches: bool) -> ExperimentConfig:
        return root.model_copy(
            update={
                "name": name,
                "ablation": off.model_copy(update=switches),
                "tags": [name],
            }
        )

    return {
        "naive_rag": make("naive_rag"),
        "plus_metadata": make("plus_metadata", use_metadata_filter=True),
        "plus_struct_chunk": make(
            "plus_struct_chunk", use_metadata_filter=True, use_struct_chunk=True
        ),
        "plus_hybrid": make(
            "plus_hybrid",
            use_metadata_filter=True,
            use_struct_chunk=True,
            use_hybrid_retrieval=True,
        ),
        "plus_temporal_rerank": make(
            "plus_temporal_rerank",
            use_metadata_filter=True,
            use_struct_chunk=True,
            use_hybrid_retrieval=True,
            use_temporal_rerank=True,
        ),
        "full_tsa_agent": make(
            "full_tsa_agent",
            use_metadata_filter=True,
            use_struct_chunk=True,
            use_hybrid_retrieval=True,
            use_temporal_rerank=True,
            use_verifier=True,
            use_multi_expert=True,
        ),
        "single_agent": make(
            "single_agent",
            use_metadata_filter=True,
            use_struct_chunk=True,
            use_hybrid_retrieval=True,
            use_temporal_rerank=True,
            use_verifier=False,
            use_multi_expert=False,
        ),
    }
