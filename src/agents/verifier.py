"""核验智能体（RQ3）：事实一致性打分与证据回查判定。

默认提供离线可复现的规则核验器（数字支撑率 + 年份一致性 + 证据时效），
接入 LLM 后由 configurable["verifier_llm"] 或真实 API 分支替代，
输出统一 JSON 结构，便于落盘统计 faithfulness 与时效错配率。
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, TypedDict

from configs.experiment import ExperimentConfig
from src.retrieval.temporal_rerank import temporal_mismatch_rate

NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?%?")
YEAR_PATTERN = re.compile(r"(?:19|20)\d{2}")


class VerificationResult(TypedDict, total=False):
    """核验输出。"""

    passed: bool
    faithfulness_score: float
    number_support: float
    temporal_mismatch: float
    issues: list[str]
    evidence_ids: list[str]
    mode: str


def rule_verify(
    answer: str,
    docs: list[dict[str, Any]],
    question_year: int | None = None,
) -> VerificationResult:
    """离线规则核验：检查答案中的数字是否有证据支撑、年份是否错配。"""
    corpus = " ".join(str(d.get("text", "")) for d in docs)
    corpus_nums = set(NUMBER_PATTERN.findall(corpus))
    answer_nums = set(NUMBER_PATTERN.findall(answer or ""))
    # 排除年份数字本身，避免把「2024」误判为财务数值
    value_nums = {n for n in answer_nums if not YEAR_PATTERN.fullmatch(n)}
    support = (
        len(value_nums & corpus_nums) / len(value_nums) if value_nums else 1.0
    )

    issues: list[str] = []
    if value_nums and support < 0.6:
        unsupported = sorted(value_nums - corpus_nums)
        issues.append(f"答案数值缺少证据支撑: {unsupported[:5]}")

    mismatch = temporal_mismatch_rate(docs, question_year)
    if mismatch > 0.5:
        issues.append(f"证据时效错配率偏高: {mismatch:.2f}")

    answer_years = [int(y) for y in YEAR_PATTERN.findall(answer or "")]
    if question_year is not None and answer_years and min(answer_years) < question_year:
        if not any(d.get("year") == min(answer_years) for d in docs):
            issues.append("答案引用了缺少对应证据的旧年份")

    if not docs:
        issues.append("无检索证据")
        support = 0.0

    faithfulness = round(max(0.0, min(1.0, support * (1 - 0.5 * mismatch))), 4)
    return VerificationResult(
        passed=not issues and faithfulness >= 0.75,
        faithfulness_score=faithfulness,
        number_support=round(support, 4),
        temporal_mismatch=mismatch,
        issues=issues,
        evidence_ids=[str(d.get("chunk_id", "")) for d in docs],
        mode="rule_based",
    )


def llm_verify(
    answer: str,
    docs: list[dict[str, Any]],
    question: str,
    cfg: ExperimentConfig,
    verifier: Callable[[str], str] | None = None,
) -> VerificationResult:
    """LLM 核验：要求输出 JSON {faithfulness_score, issues}；解析失败退回规则核验。"""
    evidence = "\n".join(
        f"[{d.get('chunk_id', '?')}|{d.get('year', '?')}] {d.get('text', '')}" for d in docs
    )
    prompt = (
        "你是事实核验员。只依据给定证据判断答案是否忠实，输出严格 JSON："
        '{"faithfulness_score": 0.0~1.0, "issues": ["..."]}。\n'
        f"问题：{question}\n答案：{answer}\n证据：\n{evidence}"
    )
    try:
        if verifier is not None:
            raw = verifier(prompt)
        else:
            from src.agents.nodes import _llm

            raw = _llm(cfg).invoke(prompt).content
        obj = json.loads(re.sub(r"^```(?:json)?|```$", "", raw.strip()))
        score = float(obj.get("faithfulness_score", 0.0))
        issues = [str(x) for x in obj.get("issues", [])]
        return VerificationResult(
            passed=(not issues) and score >= cfg.verifier_threshold,
            faithfulness_score=round(score, 4),
            issues=issues,
            evidence_ids=[str(d.get("chunk_id", "")) for d in docs],
            mode="llm",
        )
    except Exception:
        result = rule_verify(answer, docs, _year_from_question(question))
        result["passed"] = result["passed"] and result["faithfulness_score"] >= cfg.verifier_threshold
        return result


def _year_from_question(question: str) -> int | None:
    years = [int(y) for y in YEAR_PATTERN.findall(question or "")]
    return years[-1] if years else None


def verify_answer(
    answer: str,
    docs: list[dict[str, Any]],
    question: str,
    cfg: ExperimentConfig,
    configurable: dict[str, Any] | None = None,
) -> VerificationResult:
    """统一入口：优先使用注入的 verifier_llm，否则按 provider 选择规则/LLM 核验。"""
    opts = configurable or {}
    custom = opts.get("verifier_llm")
    if custom is not None or cfg.model.provider != "mock":
        return llm_verify(answer, docs, question, cfg, custom)
    return rule_verify(answer, docs, _year_from_question(question))
