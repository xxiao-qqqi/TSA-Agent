"""时效感知重排（RQ2）：相关度 × 时间衰减。

跨期供应链风险问答里，引用过时年份的年报片段是最典型的错误来源。
本模块把「文档年份相对问题基准年的滞后」转成衰减因子，并按乘积重排：

    final_score = relevance_score * exp(-lambda * max(0, question_year - doc_year))

同时提供论文指标「时效错配率」（top-k 中滞后超过容忍年数的证据占比）。
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable, TypedDict

from src.retrieval.structural_chunk import Chunk

YEAR_PATTERN = re.compile(r"(?:19|20)\d{2}")
COMPANY_SUFFIX = re.compile(
    r"([\u4e00-\u9fffA-Za-z0-9]{2,12}(?:股份|集团|科技|实业|能源|医药|汽车|电子|材料|化工|银行|证券|控股|有限)?公司)"
)


class RerankedChunk(TypedDict, total=False):
    """带时效分数的重排结果。"""

    chunk_id: str
    text: str
    company: str
    year: int | None
    doc_type: str
    section: str
    page: int | None
    source: str
    relevance_score: float
    time_score: float
    final_score: float
    year_gap: int | None


def extract_question_year(question: str) -> int | None:
    """从问题中抽取基准年份；优先取最后一个年份（如「2022 到 2024 年」取 2024）。"""
    years = [int(y) for y in YEAR_PATTERN.findall(question or "")]
    return years[-1] if years else None


def extract_company(question: str) -> str | None:
    """轻量公司名抽取；正式实现可替换为 NER 或公司名录匹配。"""
    m = COMPANY_SUFFIX.search(question or "")
    return m.group(1) if m else None


def temporal_decay(year_gap: int | None, lam: float = 0.35) -> float:
    """时间衰减因子；年份缺失时给保守值 0.5，避免无年份证据被过度放大。"""
    if year_gap is None:
        return 0.5
    gap = max(0, year_gap)
    return math.exp(-lam * gap)


def time_aware_rerank(
    query: str,
    docs: list[Chunk],
    question_year: int | None,
    lam: float = 0.35,
    top_k: int = 4,
    relevance_scorer: Callable[[str, list[Chunk]], list[float]] | None = None,
) -> list[RerankedChunk]:
    """按相关度 × 时间衰减重排候选片段。

    Args:
        query: 检索问题。
        docs: 候选片段（含 score / dense_score / lexical_score 之一）。
        question_year: 问题基准年份；None 时退化为按相关度排序。
        lam: 时间衰减系数，越大越偏好新年份。
        top_k: 返回条数。
        relevance_scorer: 可选 cross-encoder 打分函数，返回与 docs 等长的分数。
    """
    if not docs:
        return []
    if relevance_scorer is not None:
        rel = relevance_scorer(query, docs)
    elif any(d.get("score") is not None or d.get("dense_score") is not None for d in docs):
        rel = [float(d.get("score", d.get("dense_score", 0.0))) for d in docs]
    else:
        # 无检索分数时（如直接对原始 chunk 重排）用轻量词面重合度兜底
        q_tokens = set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", query.lower()))
        rel = [
            len(q_tokens & set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", d.get("text", "").lower())))
            / max(len(q_tokens), 1)
            for d in docs
        ]
    max_rel = max(rel) if rel else 0.0
    if max_rel > 0:
        rel = [r / max_rel for r in rel]

    ranked: list[RerankedChunk] = []
    for doc, relevance in zip(docs, rel):
        doc_year = doc.get("year")
        gap = (
            max(0, question_year - doc_year)
            if (question_year is not None and doc_year is not None)
            else None
        )
        t_score = temporal_decay(gap, lam) if question_year is not None else 1.0
        item = RerankedChunk(dict(doc))
        item.update(
            {
                "relevance_score": round(relevance, 6),
                "time_score": round(t_score, 6),
                "final_score": round(relevance * t_score, 6),
                "year_gap": gap,
            }
        )
        ranked.append(item)

    ranked.sort(key=lambda d: d.get("final_score", 0.0), reverse=True)
    return ranked[:top_k]


def temporal_mismatch_rate(
    docs: list[dict[str, Any]], question_year: int | None, tolerance: int = 0
) -> float:
    """计算时效错配率：引用证据中滞后超过 tolerance 年的比例。"""
    if not docs or question_year is None:
        return 0.0
    mismatched = 0
    for d in docs:
        year = d.get("year")
        if year is not None and (question_year - year) > tolerance:
            mismatched += 1
        elif year is None:
            mismatched += 1  # 无法确认时效，按错配计（保守口径）
    return round(mismatched / len(docs), 4)
