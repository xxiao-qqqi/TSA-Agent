"""LangGraph 共享状态定义。"""
from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph import add_messages


def merge_dicts(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """节点 meta 增量合并，避免后写节点覆盖前序节点的实验日志。"""
    return {**left, **right}


class Document(TypedDict, total=False):
    """检索到的单个片段。"""

    chunk_id: str
    text: str
    source: str
    page: int | None
    dense_score: float
    lexical_score: float
    score: float


class TSAState(TypedDict, total=False):
    """TSA-Agent 状态图在节点间传递的共享状态。"""

    # 输入
    question: str
    messages: Annotated[list[BaseMessage], add_messages]

    # 查询与检索链路
    rewritten_query: str
    retrieved_docs: list[Document]
    reranked_docs: list[Document]
    financial_context: dict[str, Any]

    # 生成与校验
    answer: str
    citations: list[str]
    reflection_notes: list[str]

    # 控制与评估
    iteration: int
    eval_result: dict[str, Any]
    errors: list[str]
    meta: Annotated[dict[str, Any], merge_dicts]
