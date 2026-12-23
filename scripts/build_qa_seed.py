"""基于年报切块、财务指标、供应链解析结果与违规公告台账，生成带证据 chunk 的 QA 种子集。

输出：data/benchmark/qa_seed.jsonl（格式对齐 QAItem）
题型覆盖：
- numeric      前五大客户/供应商合计金额与占比（证据 = 年报对应页 chunk）
- numeric      营业总收入及同比增速（证据优先匹配含该金额的 chunk，否则回退主要会计数据页）
- comparative  同公司相邻年度前五名客户集中度变化（证据 = 两个年度对应 chunk）
- factual      违规/问询类公告事项（证据 = 公告正文首个 chunk）

用法：
    python scripts/build_qa_seed.py
"""
from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]

CHUNKS = PROJECT_ROOT / "data" / "processed" / "chunks.jsonl"
MANIFEST = PROJECT_ROOT / "data" / "processed" / "manifest.json"
AUTO_SC = PROJECT_ROOT / "data" / "raw" / "supply_chain" / "annual_report_supply_chain_auto.csv"
FIN_CSV = PROJECT_ROOT / "data" / "raw" / "financial" / "financial_indicators.csv"
VIOL_CSV = PROJECT_ROOT / "data" / "raw" / "_meta" / "violations_selected.csv"
OUT = PROJECT_ROOT / "data" / "benchmark" / "qa_seed.jsonl"


def fmt_wan(v: float) -> str:
    return f"{v:,.2f} 万元"


def fmt_pct(r: float) -> str:
    return f"{r * 100:.2f}%"


def load_chunks() -> list[dict[str, Any]]:
    rows = []
    with CHUNKS.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def main() -> None:
    chunks = load_chunks()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    reports = {r["report_id"]: r for r in manifest["reports"]}
    # 索引：年报 (company, year) -> 按页分组 chunks
    by_comp_year_page: dict[tuple[str, int], dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    by_report: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in chunks:
        by_report[c["report_id"]].append(c)
        if c["doc_type"] == "annual_report" and c["year"]:
            by_comp_year_page[(c["company"], int(c["year"]))][c["page"]].append(c)
    # chunks 列表按页内顺序排序
    for d in by_report.values():
        d.sort(key=lambda x: (x.get("page") or 0, x.get("chunk_index") or 0))

    # 年报 report_id by (company, year)
    report_by_cy: dict[tuple[str, int], str] = {}
    for rid, r in reports.items():
        if r["doc_type"] == "annual_report" and r["year"]:
            report_by_cy[(r["company"], int(r["year"]))] = rid

    auto_rows = list(csv.DictReader(AUTO_SC.open(encoding="utf-8-sig")))
    fin_rows = list(csv.DictReader(FIN_CSV.open(encoding="utf-8-sig")))
    viol_rows = list(csv.DictReader(VIOL_CSV.open(encoding="utf-8-sig")))

    fin: dict[tuple[str, int, str], float] = {}
    fin_name: dict[str, str] = {}
    for r in fin_rows:
        fin[(r["stock_code"], int(r["year"]), r["indicator"])] = float(r["value"])
        fin_name[r["stock_code"]] = r["company"]

    qa: list[dict[str, Any]] = []
    seq = 0

    def add(question: str, answer: str, evidence: list[str], qtype: str, diff: str, source: str, meta: dict[str, Any]) -> None:
        nonlocal seq
        if not evidence or any(not e for e in evidence):
            return
        seq += 1
        qa.append(
            {
                "qa_id": f"qa-{seq:03d}",
                "question": question,
                "answer": answer,
                "evidence_chunk_ids": evidence,
                "source": source,
                "question_type": qtype,
                "difficulty": diff,
                "metadata": meta,
            }
        )

    def chunk_on_page(company: str, year: int, page: int, keywords: list[str]) -> str | None:
        pages = by_comp_year_page.get((company, year), {})
        cands = pages.get(page, [])
        if not cands:
            # 页码可能因 chunk 跨页偏移，扩大 ±1 页查找
            for p in (page - 1, page + 1):
                cands = pages.get(p, [])
                if cands:
                    page = p
                    break
        if not cands:
            return None
        for c in cands:
            if any(k in c["text"] for k in keywords):
                return c["chunk_id"]
        return cands[0]["chunk_id"]

    def _norm(t: str) -> str:
        return t.replace(" ", "").replace("\n", "").replace("\u3000", "")

    def find_evidence(company: str, year: int, values: list[str], keywords: list[str], page: int | None = None) -> str | None:
        """在该公司该年度年报的全部分块中，找出同时命中答案数值（越多越好）与关键词的证据 chunk。"""
        rid = report_by_cy.get((company, year))
        if not rid:
            return None
        cands = by_report[rid]
        if page is not None:
            # 优先页码附近的分块（允许 ±1 页）
            near = [c for c in cands if c.get("page") and abs(c["page"] - page) <= 1]
            cands = near or cands
        vals = [v for v in values if v]
        best, best_score = None, 0.0
        for c in cands:
            tn = _norm(c["text"])
            score = sum(1.0 for v in vals if v in tn)
            if score == 0:
                continue
            if any(k in c["text"] for k in keywords):
                score += 0.25
            if score > best_score:
                best, best_score = c["chunk_id"], score
        return best

    # ---------- 1) 前五大客户/供应商合计（numeric） ----------
    totals: dict[tuple[str, str, int], dict[str, str]] = {}
    for r in auto_rows:
        if r["counterparty"] not in ("前五名客户合计", "前五名供应商合计"):
            continue
        if not r["amount_wan"]:
            continue
        totals[(r["stock_code"], r["side"], int(r["year"]))] = r

    for (code, side, year), r in sorted(totals.items(), key=lambda x: (x[0][0], x[0][2], x[0][1])):
        company = fin_name.get(code, "")
        page = int(r["page"])
        kw = ["前五名客户", "前5名客户", "前五大客户"] if side == "customer" else ["前五名供应商", "前5名供应商", "前五大供应商"]
        amt = float(r["amount_wan"])
        amt_vals = [f"{amt:,.2f}", f"{amt:.2f}", f"{amt:,.0f}", f"{amt * 10000:,.2f}", f"{amt * 10000:,.0f}"]
        cid = find_evidence(company, year, amt_vals, kw, page=page)
        if not cid:
            continue
        ratio_s = f"，占年度{'销售' if side == 'customer' else '采购'}总额 {fmt_pct(float(r['ratio']))}" if r.get("ratio") else ""
        label = "前五名客户合计销售额" if side == "customer" else "前五名供应商合计采购额"
        add(
            f"{year} 年{company}（{code}）{label}是多少，占年度总额比例如何？",
            f"{fmt_wan(amt)}{ratio_s}。",
            [cid],
            "numeric",
            "easy",
            r["source_file"].split("/")[-1],
            {"stock_code": code, "company": company, "year": year, "topic": "supply_chain_concentration", "evidence_page": page},
        )

    # ---------- 2) 个别披露了名称的客户/供应商（numeric，较难） ----------
    anonym_re = re.compile(r"^(客户|供应商|单位|客户[A-Z]|供应商[A-Z])[\sA-Za-z0-9一二三四五六七八九十]+$")
    for r in sorted(auto_rows, key=lambda x: (x["stock_code"], x["year"], x["side"], x["counterparty"])):
        name = r["counterparty"]
        if name in ("前五名客户合计", "前五名供应商合计"):
            continue
        if not r["amount_wan"] or not r["ratio"] or anonym_re.fullmatch(name):
            continue
        if len(name) < 4:
            continue
        code, year = r["stock_code"], int(r["year"])
        company = fin_name.get(code, "")
        page = int(r["page"])
        kw = ["前五名客户", "前5名客户", "客户", "销售额"] if r["side"] == "customer" else ["前五名供应商", "前5名供应商", "供应商", "采购额"]
        amt = float(r["amount_wan"])
        pct = float(r["ratio"]) * 100
        vals = [f"{amt:,.2f}", f"{amt:.2f}", f"{amt * 10000:,.2f}", f"{amt * 10000:,.0f}", name]
        cid = find_evidence(company, year, vals, kw, page=page)
        if not cid:
            continue
        role = "客户" if r["side"] == "customer" else "供应商"
        add(
            f"{year} 年{company}前五大{role}中，{name}的{'销售额' if role == '客户' else '采购额'}及占比分别是多少？",
            f"{name} 为 {fmt_wan(float(r['amount_wan']))}，占比 {fmt_pct(float(r['ratio']))}。",
            [cid],
            "numeric",
            "medium",
            r["source_file"].split("/")[-1],
            {"stock_code": code, "company": company, "year": year, "topic": "supply_chain_detail", "counterparty": name, "evidence_page": page},
        )

    # ---------- 3) 营业总收入与同比增速（numeric / comparative） ----------
    fin_by_cy: dict[tuple[str, int], dict[str, float]] = defaultdict(dict)
    for (code, year, ind), val in fin.items():
        fin_by_cy[(code, year)][ind] = val

    def find_amount_chunk(code: str, year: int, value: float) -> str | None:
        """仅在年报正文中确实出现该金额（且所在 chunk 是会计数据/利润表语境）时才作为证据。"""
        company = fin_name.get(code, "")
        rid = report_by_cy.get((company, year))
        if not rid:
            return None
        patterns = [f"{value:,.2f}", f"{value:,.0f}", f"{value:.2f}"]
        yi = value / 1e8
        patterns += [f"{yi:,.2f}", f"{yi:.2f}亿元", f"{yi:.2f} 亿元"]
        keywords = ("营业收入", "营业总收入", "净利润", "归属于上市公司股东", "主要会计数据")
        for c in by_report[rid]:
            t = c["text"].replace(" ", "").replace("\n", "")
            if any(p in t for p in patterns) and any(k in c["text"] for k in keywords):
                return c["chunk_id"]
        # 未能在年报正文中匹配到该金额则不生成题目，避免答案与证据页口径不一致
        return None

    for code, year in sorted({(r["stock_code"], int(r["year"])) for r in fin_rows}):
        metrics = fin_by_cy.get((code, year), {})
        rev = metrics.get("营业总收入")
        if rev is None:
            continue
        company = fin_name.get(code, "")
        cid = find_amount_chunk(code, year, rev)
        if not cid:
            continue
        prev = fin_by_cy.get((code, year - 1), {}).get("营业总收入")
        if prev and prev != 0:
            growth = (rev - prev) / abs(prev) * 100
            add(
                f"{year} 年{company}的营业总收入是多少？相比 {year - 1} 年同比增速如何？",
                f"{year} 年营业总收入 {rev / 1e8:,.2f} 亿元，较 {year - 1} 年（{prev / 1e8:,.2f} 亿元）同比增长 {growth:.2f}%。",
                [cid],
                "comparative",
                "medium",
                f"{code}_{company}_{year}年报.pdf",
                {"stock_code": code, "company": company, "year": year, "topic": "financial_revenue", "value_rule": "营业总收入"},
            )
        else:
            add(
                f"{year} 年{company}的营业总收入是多少？",
                f"{year} 年营业总收入 {rev / 1e8:,.2f} 亿元。",
                [cid],
                "numeric",
                "easy",
                f"{code}_{company}_{year}年报.pdf",
                {"stock_code": code, "company": company, "year": year, "topic": "financial_revenue", "value_rule": "营业总收入"},
            )

    # ---------- 4) 归母净利润（numeric） ----------
    for code, year in sorted({(r["stock_code"], int(r["year"])) for r in fin_rows}):
        np_ = fin_by_cy.get((code, year), {}).get("归母净利润")
        if np_ is None:
            continue
        company = fin_name.get(code, "")
        cid = find_amount_chunk(code, year, np_)
        if not cid:
            continue
        add(
            f"{year} 年{company}归属于母公司股东的净利润是多少？",
            f"{year} 年归母净利润为 {np_ / 1e8:,.2f} 亿元。",
            [cid],
            "numeric",
            "easy",
            f"{code}_{company}_{year}年报.pdf",
            {"stock_code": code, "company": company, "year": year, "topic": "financial_profit", "value_rule": "归母净利润"},
        )

    # ---------- 5) 相邻年度集中度变化（comparative，RQ2 时效对比） ----------
    years_by_code: dict[str, list[int]] = defaultdict(list)
    for (code, side, year) in totals:
        years_by_code[code].append(year)
    for code, ys in sorted(years_by_code.items()):
        company = fin_name.get(code, "")
        years_sorted = sorted(set(ys))
        for y0, y1 in zip(years_sorted, years_sorted[1:]):
            if y1 - y0 > 2:
                continue
            for side in ("customer", "supplier"):
                a = totals.get((code, side, y0))
                b = totals.get((code, side, y1))
                if not a or not b or not a["ratio"] or not b["ratio"]:
                    continue
                kw = ["前五名客户", "前5名客户"] if side == "customer" else ["前五名供应商", "前5名供应商"]
                r0_raw, r1_raw = float(a["ratio"]) * 100, float(b["ratio"]) * 100
                c0 = find_evidence(company, y0, [f"{r0_raw:.2f}"], kw, page=int(a["page"]))
                c1 = find_evidence(company, y1, [f"{r1_raw:.2f}"], kw, page=int(b["page"]))
                if not c0 or not c1:
                    continue
                r0, r1 = float(a["ratio"]) * 100, float(b["ratio"]) * 100
                role = "客户" if side == "customer" else "供应商"
                add(
                    f"对比{company} {y0} 年与 {y1} 年前五名{role}集中度（占年度总额比例），变化了多少个百分点？",
                    f"{y0} 年为 {r0:.2f}%，{y1} 年为 {r1:.2f}%，变化 {r1 - r0:+.2f} 个百分点（{y1 - y0} 个年度）。",
                    [c0, c1],
                    "comparative",
                    "hard",
                    f"{code}_{company}_{y1}年报.pdf",
                    {"stock_code": code, "company": company, "years": [y0, y1], "topic": "temporal_concentration"},
                )

    # ---------- 6) 违规/问询公告事实题（factual） ----------
    for r in viol_rows:
        title = r.get("title", "")
        if not title or r.get("status") not in ("downloaded", "skipped_existing"):
            continue
        if "不存在" in title or "摘要" in title:
            continue
        company, code = r["name"], r["code"]
        # 找对应的 violation report 记录
        fname = r.get("path", "").split("/")[-1]
        rid = None
        for rid_, rep in reports.items():
            if rep["doc_type"] == "violation" and rep["source_file"].endswith(fname):
                rid = rid_
                break
        if not rid:
            continue
        vchunks = by_report.get(rid, [])
        if not vchunks:
            continue
        ev = vchunks[0]["chunk_id"]
        tier_label = {"1": "处罚/监管措施类", "2": "问询/关注函类", "3": "诉讼/其他违规类"}.get(str(r.get("tier")), "违规相关")
        add(
            f"{company}（{code}）在 {r.get('year')} 年披露的《{title}》属于哪一类事项？",
            f"属于{tier_label}公告，具体标题为《{title}》，披露日期 {r.get('announcement_date')}。",
            [ev],
            "factual",
            "medium",
            fname,
            {"stock_code": code, "company": company, "year": int(r["year"]) if str(r.get("year", "")).isdigit() else None, "topic": "violation_announcement", "tier": r.get("tier")},
        )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for item in qa:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    from collections import Counter

    types = Counter(x["question_type"] for x in qa)
    topics = Counter(x["metadata"].get("topic") for x in qa)
    print(f"QA seed written: {len(qa)} items -> {OUT}")
    print("question_type:", dict(types))
    print("topic:", dict(topics))
    print("companies:", len({x['metadata'].get('stock_code') for x in qa}))


if __name__ == "__main__":
    main()
