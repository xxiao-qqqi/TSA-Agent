"""清洗 CSMAR 供应链数据，并合并年报原文解析补充的供应链记录。

输入（均为 UTF-8 CSV，来源：CSMAR 原始导出的表格素材）：
    data/raw/supply_chain/csmar_supply_chain_export.csv
可选输入（由 scripts/parse_supply_chain_reports.py 生成）：
    data/raw/supply_chain/annual_report_supply_chain_auto.csv

输出（data/processed/supply_chain/）：
    supply_chain_clean_flat.csv   —— 去重、代码标准化、行业统一、带质量标记的明细
    supply_chain_suppliers.csv    —— 供应商侧（按 年份×公司×供应商×采购额 去重）
    supply_chain_customers.csv    —— 客户侧（按 年份×公司×客户×销售额 去重）
    supply_chain_conflicts.csv    —— 口径冲突记录（占比不一致的备选口径）
    cleaning_summary.json         —— 清洗统计，供报告与入库脚本引用
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_CSV = PROJECT_ROOT / "data" / "raw" / "supply_chain" / "csmar_supply_chain_export.csv"
AUTO_CSV = PROJECT_ROOT / "data" / "raw" / "supply_chain" / "annual_report_supply_chain_auto.csv"
OUT_DIR = PROJECT_ROOT / "data" / "processed" / "supply_chain"

ORIG_COLS = [
    "年份", "股票代码", "股票简称", "行业名称", "行业代码", "省份", "城市", "区县", "区县代码",
    "上市状态", "上游供应商", "供应商股票代码", "供应商关联-股票代码", "供应商采购额_万元",
    "供应商采购额占比", "下游客户", "客户股票代码", "客户关联-股票代码", "客户销售额_万元", "客户销售额占比",
]

# 旧分类 / 不一致口径 → 证监会 2012 分类（仅映射有把握的条目，其余原样保留）
INDUSTRY_STD: dict[str, tuple[str, str, str]] = {
    "G8705": ("I65", "软件和信息技术服务业", "旧分类 G8705（计算机网络开发、维护与咨询）按证监会 2012 分类归入 I65"),
    "K99": ("L72", "商务服务业", "旧分类 K99（其他社会服务业）按证监会 2012 分类归入 L72（蓝色光标）"),
}


def _norm(v: Any) -> str:
    return ("" if v is None else str(v)).strip()


def split_codes(raw: str) -> tuple[list[str], list[str], list[str]]:
    """拆分多值代码：返回 (A股6位代码, 港股5位代码, 其他)。支持 , ; ，； 、 空格 分隔。"""
    tokens = [t.strip().upper() for t in re.split(r"[,;，；、\s]+", raw or "") if t.strip()]
    a: list[str] = []
    hk: list[str] = []
    other: list[str] = []
    for t in tokens:
        if re.fullmatch(r"\d{6}", t):
            a.append(t)
        elif re.fullmatch(r"\d{5}", t):
            hk.append(t)
        else:
            other.append(t)
    return sorted(set(a)), sorted(set(hk)), sorted(set(other))


def join_codes(codes: list[str]) -> str:
    return ";".join(codes)


def build_flat_record(src: dict[str, str]) -> dict[str, Any]:
    year = int(_norm(src.get("年份")))
    code = _norm(src.get("股票代码"))
    sup_a, sup_hk, sup_other = split_codes(src.get("供应商股票代码", ""))
    sup_rel_a, sup_rel_hk, sup_rel_other = split_codes(src.get("供应商关联-股票代码", ""))
    cus_a, cus_hk, cus_other = split_codes(src.get("客户股票代码", ""))
    cus_rel_a, cus_rel_hk, cus_rel_other = split_codes(src.get("客户关联-股票代码", ""))

    ind_code = _norm(src.get("行业代码"))
    ind_name = _norm(src.get("行业名称"))
    std = INDUSTRY_STD.get(ind_code)
    ind_std_code, ind_std_name, ind_note = std if std else (ind_code, ind_name, "")

    def is_internal(codes: list[str], rel: list[str]) -> bool:
        return code in codes or code in rel

    sup_internal = is_internal(sup_a, sup_rel_a)
    cus_internal = is_internal(cus_a, cus_rel_a)

    return {
        "source_row": int(src.get("源行号") or 0),
        "year": year,
        "stock_code": code,
        "stock_name": _norm(src.get("股票简称")),
        "industry_name_raw": ind_name,
        "industry_code_raw": ind_code,
        "industry_code_std": ind_std_code,
        "industry_name_std": ind_std_name,
        "industry_map_note": ind_note,
        "province": _norm(src.get("省份")),
        "city": _norm(src.get("城市")),
        "county": _norm(src.get("区县")),
        "county_code": _norm(src.get("区县代码")),
        "listing_status": _norm(src.get("上市状态")),
        "upstream_supplier": _norm(src.get("上游供应商")),
        "supplier_stock_codes_raw": _norm(src.get("供应商股票代码")),
        "supplier_stock_codes": join_codes(sup_a),
        "supplier_hk_codes": join_codes(sup_hk),
        "supplier_other_codes": join_codes(sup_other),
        "supplier_related_raw": _norm(src.get("供应商关联-股票代码")),
        "supplier_related_codes": join_codes(sup_rel_a),
        "supplier_related_hk_codes": join_codes(sup_rel_hk),
        "supplier_related_other_codes": join_codes(sup_rel_other),
        "supplier_purchase_wan": float(src["供应商采购额_万元"]) if _norm(src.get("供应商采购额_万元")) else None,
        "supplier_purchase_ratio": float(src["供应商采购额占比"]) if _norm(src.get("供应商采购额占比")) else None,
        "supplier_is_internal": int(sup_internal),
        "supplier_counterparty_listed": int(bool(sup_a or sup_hk)),
        "downstream_customer": _norm(src.get("下游客户")),
        "customer_stock_codes_raw": _norm(src.get("客户股票代码")),
        "customer_stock_codes": join_codes(cus_a),
        "customer_hk_codes": join_codes(cus_hk),
        "customer_other_codes": join_codes(cus_other),
        "customer_related_raw": _norm(src.get("客户关联-股票代码")),
        "customer_related_codes": join_codes(cus_rel_a),
        "customer_related_hk_codes": join_codes(cus_rel_hk),
        "customer_related_other_codes": join_codes(cus_rel_other),
        "customer_sales_wan": float(src["客户销售额_万元"]) if _norm(src.get("客户销售额_万元")) else None,
        "customer_sales_ratio": float(src["客户销售额占比"]) if _norm(src.get("客户销售额占比")) else None,
        "customer_is_internal": int(cus_internal),
        "customer_counterparty_listed": int(bool(cus_a or cus_hk)),
        "is_internal_related": int(sup_internal or cus_internal),
        "is_related_party": int(
            bool(sup_rel_a or sup_rel_hk or sup_rel_other or cus_rel_a or cus_rel_hk or cus_rel_other)
            or sup_internal
            or cus_internal
        ),
        "conflict_flag": 0,
        "conflict_note": "",
        "source_type": "csmar_original",
        "source_file": "supply_chain_data.xlsx",
    }


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        fields = list(rows[0].keys()) if rows else []
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fields})


def side_tables(flat: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把交叉展开的明细拆成去重后的供应商侧、客户侧两张表。"""
    shared = [
        "year", "stock_code", "stock_name", "industry_code_std", "industry_name_std",
        "province", "city", "listing_status",
    ]
    suppliers: dict[tuple, dict[str, Any]] = {}
    customers: dict[tuple, dict[str, Any]] = {}

    for r in flat:
        if r["upstream_supplier"]:
            key = (r["year"], r["stock_code"], r["upstream_supplier"], r["supplier_purchase_wan"])
            if key not in suppliers:
                suppliers[key] = {
                    "side": "supplier",
                    **{k: r[k] for k in shared},
                    "counterparty": r["upstream_supplier"],
                    "counterparty_stock_codes_raw": r["supplier_stock_codes_raw"],
                    "counterparty_stock_codes": r["supplier_stock_codes"],
                    "counterparty_hk_codes": r["supplier_hk_codes"],
                    "related_codes_raw": r["supplier_related_raw"],
                    "related_codes": r["supplier_related_codes"],
                    "related_hk_codes": r["supplier_related_hk_codes"],
                    "amount_wan": r["supplier_purchase_wan"],
                    "ratio": r["supplier_purchase_ratio"],
                    "is_internal_related": r["supplier_is_internal"],
                    "counterparty_listed": r["supplier_counterparty_listed"],
                    "is_related_party": r["is_related_party"],
                    "source_type": r["source_type"],
                    "source_row": str(r["source_row"]),
                    "source_file": r["source_file"],
                    "page": "",
                    "extraction_note": "",
                }
            else:
                suppliers[key]["source_row"] += f",{r['source_row']}"

        if r["downstream_customer"]:
            key = (r["year"], r["stock_code"], r["downstream_customer"], r["customer_sales_wan"])
            if key not in customers:
                customers[key] = {
                    "side": "customer",
                    **{k: r[k] for k in shared},
                    "counterparty": r["downstream_customer"],
                    "counterparty_stock_codes_raw": r["customer_stock_codes_raw"],
                    "counterparty_stock_codes": r["customer_stock_codes"],
                    "counterparty_hk_codes": r["customer_hk_codes"],
                    "related_codes_raw": r["customer_related_raw"],
                    "related_codes": r["customer_related_codes"],
                    "related_hk_codes": r["customer_related_hk_codes"],
                    "amount_wan": r["customer_sales_wan"],
                    "ratio": r["customer_sales_ratio"],
                    "is_internal_related": r["customer_is_internal"],
                    "counterparty_listed": r["customer_counterparty_listed"],
                    "is_related_party": r["is_related_party"],
                    "source_type": r["source_type"],
                    "source_row": str(r["source_row"]),
                    "source_file": r["source_file"],
                    "page": "",
                    "extraction_note": "",
                }
            else:
                customers[key]["source_row"] += f",{r['source_row']}"

    sort_key = lambda x: (x["stock_code"], x["year"], -float(x["amount_wan"] or 0), x["counterparty"])  # noqa: E731
    return sorted(suppliers.values(), key=sort_key), sorted(customers.values(), key=sort_key)


def merge_auto(suppliers: list[dict[str, Any]], customers: list[dict[str, Any]]) -> tuple[int, int]:
    """合并年报原文自动解析的补充记录（如存在）。"""
    if not AUTO_CSV.exists():
        return 0, 0
    company_meta: dict[str, dict[str, str]] = {}
    for r in suppliers + customers:
        company_meta.setdefault(r["stock_code"], {k: r.get(k, "") for k in ("stock_name", "industry_code_std", "industry_name_std", "province", "city", "listing_status")})

    added_s, added_c = 0, 0
    with AUTO_CSV.open(encoding="utf-8-sig", newline="") as f:
        for a in csv.DictReader(f):
            code = _norm(a.get("stock_code"))
            side = _norm(a.get("side")).lower()
            if side not in {"supplier", "customer"} or not code:
                continue
            year_s = _norm(a.get("year"))
            if not year_s.isdigit():
                continue
            meta = company_meta.get(code, {})
            rec = {
                "side": side,
                **{k: meta.get(k, "") for k in ("stock_name", "industry_code_std", "industry_name_std", "province", "city", "listing_status")},
                "year": int(year_s),
                "stock_code": code,
                "counterparty": _norm(a.get("counterparty")) or ("前五名供应商合计" if side == "supplier" else "前五名客户合计"),
                "counterparty_stock_codes_raw": _norm(a.get("counterparty_stock_codes", "")),
                "counterparty_stock_codes": _norm(a.get("counterparty_stock_codes", "")),
                "counterparty_hk_codes": "",
                "related_codes_raw": "",
                "related_codes": "",
                "related_hk_codes": "",
                "amount_wan": float(a["amount_wan"]) if _norm(a.get("amount_wan")) else None,
                "ratio": float(a["ratio"]) if _norm(a.get("ratio")) else None,
                "is_internal_related": 0,
                "counterparty_listed": 0,
                "is_related_party": 0,
                "source_type": "annual_report_auto",
                "source_row": "",
                "source_file": _norm(a.get("source_file")) or _norm(a.get("source")) or "annual_report",
                "page": _norm(a.get("page")),
                "extraction_note": _norm(a.get("extraction_note")) or _norm(a.get("snippet"))[:300],
            }
            if side == "supplier":
                suppliers.append(rec)
                added_s += 1
            else:
                customers.append(rec)
                added_c += 1
    suppliers.sort(key=lambda x: (x["stock_code"], x["year"], str(x["source_type"]), -float(x["amount_wan"] or 0)))
    customers.sort(key=lambda x: (x["stock_code"], x["year"], str(x["source_type"]), -float(x["amount_wan"] or 0)))
    return added_s, added_c


def main() -> None:
    with RAW_CSV.open(encoding="utf-8-sig", newline="") as f:
        raw = list(csv.DictReader(f))
    raw = [{k: _norm(v) for k, v in r.items()} for r in raw]
    assert raw, f"empty input: {RAW_CSV}"

    # 1) 完全重复行去重（保留首次出现的源行号）
    full_freq = Counter(tuple(r[c] for c in ORIG_COLS) for r in raw)
    seen: dict[tuple, str] = {}
    unique: list[dict[str, str]] = []
    removed_rows: list[dict[str, Any]] = []
    for r in raw:
        key = tuple(r[c] for c in ORIG_COLS)
        if key in seen:
            removed_rows.append({"源行号": r["源行号"], "保留源行号": seen[key], "原因": "与前面记录完全相同（20 列全一致）"})
            continue
        seen[key] = r["源行号"]
        unique.append(r)

    # 2) 口径冲突检测：同(年份, 公司, 供应商, 采购额, 客户, 销售额)但占比不同
    def group_key(r: dict[str, str]) -> tuple:
        return (r["年份"], r["股票代码"], r["上游供应商"], r["供应商采购额_万元"], r["下游客户"], r["客户销售额_万元"])

    groups: dict[tuple, list[dict[str, str]]] = defaultdict(list)
    for r in unique:
        groups[group_key(r)].append(r)

    conflicts: list[dict[str, Any]] = []
    primary_rows: list[dict[str, str]] = []
    conflict_dropped = 0
    n_conflict_groups = 0
    for key, rows in groups.items():
        variants: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
        for r in rows:
            variants[(r["供应商采购额占比"], r["客户销售额占比"])].append(r)
        if len(variants) > 1:
            n_conflict_groups += 1
            # 以原始出现频次高者为主口径；频次相同取源行号更早者
            ranked = sorted(
                variants.items(),
                key=lambda kv: (-len(kv[1]), min(int(x["源行号"]) for x in kv[1])),
            )
            primary_variant = ranked[0][0]
            for variant, vrows in ranked:
                for r in vrows:
                    conflicts.append(
                        {
                            "源行号": r["源行号"],
                            "年份": r["年份"],
                            "股票代码": r["股票代码"],
                            "股票简称": r["股票简称"],
                            "上游供应商": r["上游供应商"],
                            "下游客户": r["下游客户"],
                            "供应商采购额_万元": r["供应商采购额_万元"],
                            "客户销售额_万元": r["客户销售额_万元"],
                            "供应商采购额占比": r["供应商采购额占比"],
                            "客户销售额占比": r["客户销售额占比"],
                            "同口径出现次数": len(vrows),
                            "采用主口径": "是" if variant == primary_variant else "否",
                            "说明": "同一交易在源表中以不同占比口径重复出现；主数据保留频次更高/源行号更早的口径",
                        }
                    )
                    if variant != primary_variant:
                        conflict_dropped += 1
            for r in rows:
                if (r["供应商采购额占比"], r["客户销售额占比"]) == primary_variant:
                    r = dict(r)
                    r["_conflict"] = "1"
                    primary_rows.append(r)
        else:
            primary_rows.extend(rows)

    # 3) 构建清洗后扁平表
    flat: list[dict[str, Any]] = []
    for r in primary_rows:
        rec = build_flat_record(r)
        if r.get("_conflict"):
            rec["conflict_flag"] = 1
            rec["conflict_note"] = "同交易存在另一占比口径，另一口径见 supply_chain_conflicts.csv"
        flat.append(rec)
    flat.sort(key=lambda x: (x["stock_code"], x["year"], x["source_row"]))

    # 4) 输出
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_csv(OUT_DIR / "supply_chain_clean_flat.csv", flat)

    suppliers, customers = side_tables(flat)
    added_s, added_c = merge_auto(suppliers, customers)
    write_csv(OUT_DIR / "supply_chain_suppliers.csv", suppliers)
    write_csv(OUT_DIR / "supply_chain_customers.csv", customers)
    write_csv(
        OUT_DIR / "supply_chain_conflicts.csv",
        conflicts,
        ["源行号", "年份", "股票代码", "股票简称", "上游供应商", "下游客户", "供应商采购额_万元", "客户销售额_万元",
         "供应商采购额占比", "客户销售额占比", "同口径出现次数", "采用主口径", "说明"],
    )

    # 5) 汇总统计
    years = sorted({r["year"] for r in flat})
    summary = {
        "raw_rows": len(raw),
        "raw_companies": len({r["股票代码"] for r in raw}),
        "exact_duplicate_rows_removed": len(removed_rows),
        "removed_rows": removed_rows,
        "conflict_groups": n_conflict_groups,
        "conflict_rows_dropped_from_primary": conflict_dropped,
        "clean_flat_rows": len(flat),
        "clean_companies": len({r["stock_code"] for r in flat}),
        "clean_years": [years[0], years[-1]] if years else [],
        "flat_rows_missing_supplier_side": sum(1 for r in flat if not r["upstream_supplier"]),
        "flat_rows_missing_customer_side": sum(1 for r in flat if not r["downstream_customer"]),
        "flat_rows_internal_related": sum(1 for r in flat if r["is_internal_related"]),
        "flat_rows_related_party": sum(1 for r in flat if r["is_related_party"]),
        "flat_rows_code_conflict_normalized": sum(1 for r in flat if any("," in r[k] for k in ("supplier_stock_codes", "supplier_related_codes", "customer_stock_codes", "customer_related_codes"))),
        "industry_mapped_rows": sum(1 for r in flat if r["industry_map_note"]),
        "suppliers_csmar_rows": len(suppliers) - added_s,
        "customers_csmar_rows": len(customers) - added_c,
        "suppliers_auto_rows_added": added_s,
        "customers_auto_rows_added": added_c,
        "suppliers_total": len(suppliers),
        "customers_total": len(customers),
        "outputs": {
            "flat": "data/processed/supply_chain/supply_chain_clean_flat.csv",
            "suppliers": "data/processed/supply_chain/supply_chain_suppliers.csv",
            "customers": "data/processed/supply_chain/supply_chain_customers.csv",
            "conflicts": "data/processed/supply_chain/supply_chain_conflicts.csv",
        },
    }
    (OUT_DIR / "cleaning_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # 公司-年份占比合计校验（按侧内去重后应 <=1）
    warn: list[str] = []
    for side_rows, side in ((suppliers, "supplier"), (customers, "customer")):
        agg: dict[tuple[int, str], float] = defaultdict(float)
        for r in side_rows:
            if r["source_type"] == "csmar_original" and r["ratio"] is not None:
                agg[(r["year"], r["stock_code"])] += float(r["ratio"])
        for k, v in sorted(agg.items()):
            if v > 1.0001:
                warn.append(f"{side} {k[1]} {k[0]} 占比合计 {v:.4f} > 1")
    summary["ratio_sum_warnings"] = warn
    (OUT_DIR / "cleaning_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({k: summary[k] for k in summary if k not in ("removed_rows", "outputs")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
