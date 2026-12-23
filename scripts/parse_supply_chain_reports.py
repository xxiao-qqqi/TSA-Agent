"""从已入库的年报 PDF 中解析"前五名供应商 / 前五名客户"章节，生成供应链补充数据。

输出：data/raw/supply_chain/annual_report_supply_chain_auto.csv
字段：year, stock_code, side, counterparty, amount_wan, ratio, source_file, page, extraction_note, snippet
供 scripts/clean_supply_chain.py 的 merge_auto() 合并进供应链明细表。

用法：
    python scripts/parse_supply_chain_reports.py            # 全量解析 data/raw/annual_reports
    python scripts/parse_supply_chain_reports.py --limit 3  # 冒烟测试
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

ANNUAL_DIR = PROJECT_ROOT / "data" / "raw" / "annual_reports"
OUT_CSV = PROJECT_ROOT / "data" / "raw" / "supply_chain" / "annual_report_supply_chain_auto.csv"

SUPPLIER_KW = ("前五名供应商", "前5名供应商", "前五大供应商", "前5大供应商", "主要供应商")
CUSTOMER_KW = ("前五名客户", "前5名客户", "前五大客户", "前5大客户", "主要客户")

AMOUNT_RE = re.compile(r"^[¥￥]?[\d,]+(?:\.\d+)?$")
PCT_RE = re.compile(r"^[\d.]+\s*%$")
BARE_RATIO_RE = re.compile(r"^\d{1,2}(?:\.\d+)?$")
SEQ_RE = re.compile(r"^[1-5]$")


def _clean_number(s: str) -> float | None:
    s = s.replace(",", "").replace("¥", "").replace("￥", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def parse_detail_rows(lines: list[str], start: int, allow_bare_ratio: bool = False) -> list[dict[str, Any]]:
    """从"序号"表头之后扫描明细行：(序号, 名称, 金额, 占比)。"""
    rows: list[dict[str, Any]] = []
    i = start
    n = len(lines)
    while i < n and len(rows) < 5:
        tok = lines[i]
        if tok in {"合计", "总计", "小计"}:
            break
        if not SEQ_RE.fullmatch(tok):
            i += 1
            continue
        seq = int(tok)
        j = i + 1
        name_parts: list[str] = []
        amount_raw: str | None = None
        ratio_raw: str | None = None
        while j < n and j < i + 14:
            t = lines[j]
            if t in {"合计", "总计", "小计"}:
                break
            if AMOUNT_RE.fullmatch(t):
                if amount_raw is None and (name_parts or j == i + 1):
                    amount_raw = t
                    j += 1
                    if j < n:
                        nxt = lines[j]
                        if PCT_RE.fullmatch(nxt):
                            ratio_raw = nxt
                            j += 1
                        elif allow_bare_ratio and BARE_RATIO_RE.fullmatch(nxt):
                            v = _clean_number(nxt)
                            if v is not None and 0 < v <= 100:
                                ratio_raw = nxt + "%"
                                j += 1
                    break
                j += 1
                continue
            if PCT_RE.fullmatch(t) and amount_raw is not None and ratio_raw is None:
                ratio_raw = t
                j += 1
                break
            if amount_raw is None:
                if SEQ_RE.fullmatch(t):
                    break
                name_parts.append(t)
                j += 1
                continue
            break
        name = re.sub(r"[\s　]+", "", "".join(name_parts))
        amount = _clean_number(amount_raw) if amount_raw else None
        ratio = _clean_number(ratio_raw) if ratio_raw else None
        if seq in range(1, 6) and (amount is not None or name):
            rows.append({"seq": seq, "name": name, "amount": amount, "ratio": ratio})
        i = max(j, i + 1)
    return rows


def _find_aggregate(lines: list[str], label_re: str) -> float | None:
    """找到标签行后，取其后第一个数字行。"""
    for idx, line in enumerate(lines):
        if re.search(label_re, line):
            inline = re.sub(label_re, "", line).strip("：: ")
            if inline and AMOUNT_RE.match(inline):
                v = _clean_number(inline)
                if v is not None:
                    return v
            for nxt in lines[idx + 1 : idx + 3]:
                if AMOUNT_RE.match(nxt) or PCT_RE.match(nxt):
                    v = _clean_number(nxt)
                    if v is not None:
                        return v
    return None


def parse_page(text: str) -> list[dict[str, Any]]:
    """解析一页中的供应商/客户前五大表格与合计信息。"""
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.splitlines()]
    lines = [l for l in lines if l]
    joined = " ".join(lines)
    if not any(k in joined for k in SUPPLIER_KW + CUSTOMER_KW):
        return []

    # 页面金额单位 → 万元 的折算系数
    mult = 0.0001
    if "亿元" in joined:
        mult = 10000.0
    elif "万元" in joined:
        mult = 1.0
    elif "单位：元" in joined or "单位:元" in joined or "（元）" in joined or "(元)" in joined:
        mult = 0.0001

    # 1) 明细表：以"序号"表头 + 表头上下文判断是客户表还是供应商表
    detail: dict[str, list[dict[str, Any]]] = {"supplier": [], "customer": []}
    for i, tok in enumerate(lines):
        if tok != "序号":
            continue
        ctx = " ".join(lines[i + 1 : i + 6])
        side = None
        if "供应商" in ctx:
            side = "supplier"
        elif "客户" in ctx:
            side = "customer"
        if side is None:
            continue
        allow_bare = bool(re.search(r"比例\s*[（(]\s*%\s*[）)]", ctx)) or "%)" in ctx.replace(" ", "")
        rows = parse_detail_rows(lines, i + 1, allow_bare_ratio=allow_bare)
        detail[side].extend(rows)

    out: list[dict[str, Any]] = []
    for side, total_label, amount_label, prose_amt, prose_ratio, unit_mult in (
        (
            "supplier",
            r"前五名供应商合计采购金额",
            r"前五名供应商合计采购金额占年度采购总额比例",
            r"前五名供应商(?:合计)?采购额\s*([\d,]+(?:\.\d+)?)\s*(万元|亿元)",
            r"占年度采购总额\s*([\d.]+)\s*%",
            None,
        ),
        (
            "customer",
            r"前五名客户合计销售金额",
            r"前五名客户合计销售金额占年度销售总额比例",
            r"前五名客户(?:合计)?销售额\s*([\d,]+(?:\.\d+)?)\s*(万元|亿元)",
            r"占年度销售总额\s*([\d.]+)\s*%",
            None,
        ),
    ):
        # 2) 合计值/占比
        total_amt = _find_aggregate(lines, total_label)
        total_wan: float | None = round(total_amt * mult, 4) if total_amt is not None else None
        if total_wan is None:
            m = re.search(prose_amt, joined)
            if m:
                raw = _clean_number(m.group(1))
                if raw is not None:
                    total_wan = round(raw * (10000.0 if m.group(2) == "亿元" else 1.0), 4)
        total_ratio = None
        for i, l in enumerate(lines):
            if re.search(amount_label, l):
                for nxt in lines[i + 1 : i + 3]:
                    if PCT_RE.match(nxt):
                        total_ratio = _clean_number(nxt)
                        break
                if total_ratio is None:
                    inline = re.sub(amount_label, "", l).strip("：: ")
                    if PCT_RE.match(inline):
                        total_ratio = _clean_number(inline)
                break
        if total_ratio is None:
            m2 = re.search(prose_ratio, joined)
            if m2:
                total_ratio = _clean_number(m2.group(1))

        # 3) 明细行
        for r in detail[side]:
            amount_wan = round(r["amount"] * mult, 4) if r["amount"] is not None else None
            ratio = round(r["ratio"] / 100.0, 6) if r["ratio"] is not None else None
            note = f"年报前五大{('供应商' if side == 'supplier' else '客户')}第{r['seq']}名"
            if not r["name"] or re.fullmatch(r"([供客]户|供应商|客户)\s*[A-Za-z0-9一二三四五六七八九十]+", r["name"]):
                note += "；年报未披露具体名称（匿名/代号）"
            out.append(
                {
                    "side": side,
                    "counterparty": r["name"] or (f"前五名供应商第{r['seq']}名" if side == "supplier" else f"前五名客户第{r['seq']}名"),
                    "amount_wan": amount_wan,
                    "ratio": ratio,
                    "note": note,
                }
            )
        if total_wan is not None or total_ratio is not None:
            out.append(
                {
                    "side": side,
                    "counterparty": "前五名供应商合计" if side == "supplier" else "前五名客户合计",
                    "amount_wan": total_wan,
                    "ratio": round(total_ratio / 100.0, 6) if total_ratio is not None else None,
                    "note": "年报汇总口径：前五名合计金额与占比",
                }
            )
    return out


def parse_report(pdf: Path) -> tuple[list[dict[str, Any]], int]:
    import pymupdf

    pdf = Path(pdf).resolve()
    m = re.search(r"(?<!\d)(\d{6})_([^_]+)_(20\d{2})", pdf.name)
    if not m:
        return [], 0
    code, name, year = m.group(1), m.group(2), int(m.group(3))
    records: list[dict[str, Any]] = []
    hit_pages = 0
    with pymupdf.open(pdf) as doc:
        for idx, page in enumerate(doc, 1):
            text = page.get_text("text")
            if not any(k in text for k in SUPPLIER_KW + CUSTOMER_KW):
                continue
            hit_pages += 1
            for r in parse_page(text):
                records.append(
                    {
                        "year": year,
                        "stock_code": code,
                        "side": r["side"],
                        "counterparty": r["counterparty"],
                        "amount_wan": r["amount_wan"] if r["amount_wan"] is not None else "",
                        "ratio": r["ratio"] if r["ratio"] is not None else "",
                        "source_file": str(pdf.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                        "page": idx,
                        "extraction_note": r["note"],
                        "snippet": f"{name} {year} 年报第{idx}页：{r['counterparty']} 金额(万元)={r['amount_wan']} 占比={r['ratio']}",
                    }
                )
    # 同一份年报内去重：同一侧、同一名称、金额四舍五入到分 视为同一条，保留信息更完整的那条
    best: dict[tuple, dict[str, Any]] = {}
    for r in records:
        amt = r["amount_wan"]
        amt_key = round(float(amt), 2) if amt != "" else None
        key = (r["side"], r["counterparty"], amt_key)
        cur = best.get(key)
        score = (r["ratio"] != "", r["amount_wan"] != "")
        if cur is None or score > (cur["ratio"] != "", cur["amount_wan"] != ""):
            best[key] = r
    rows = sorted(best.values(), key=lambda x: (x["side"], x["page"], x["counterparty"]))
    return rows, hit_pages


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    pdfs = sorted(ANNUAL_DIR.rglob("*.pdf"))
    if args.limit:
        pdfs = pdfs[: args.limit]
    all_rows: list[dict[str, Any]] = []
    summary: list[tuple[str, int, int]] = []
    for i, pdf in enumerate(pdfs, 1):
        try:
            rows, hits = parse_report(pdf)
        except Exception as exc:  # noqa: BLE001
            print(f"[{i}/{len(pdfs)}] FAILED {pdf.name}: {type(exc).__name__}: {exc}", flush=True)
            summary.append((pdf.name, 0, 0))
            continue
        all_rows.extend(rows)
        n_detail = sum(1 for r in rows if not r["counterparty"].endswith("合计"))
        n_total = len(rows) - n_detail
        summary.append((pdf.name, n_detail, n_total))
        print(f"[{i}/{len(pdfs)}] {pdf.name[:44]:44s} hits={hits} detail={n_detail} total={n_total}", flush=True)

    fields = ["year", "stock_code", "side", "counterparty", "amount_wan", "ratio", "source_file", "page", "extraction_note", "snippet"]
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(all_rows)
    print(f"\nparsed reports: {len(summary)}, records: {len(all_rows)} -> {OUT_CSV}")


if __name__ == "__main__":
    main()
