"""MySQL 查询命令行入口（基于 src.db 查询封装）。

用法：
    python scripts/query_mysql.py overview                     # 各表行数
    python scripts/query_mysql.py chunks --company 紫光股份 --year 2024 --limit 5
    python scripts/query_mysql.py financial --stock-code 000938 --year 2024
    python scripts/query_mysql.py supply --side supplier --year 2024
    python scripts/query_mysql.py violations --stock-code 000938
    python scripts/query_mysql.py qa --question-type numeric --limit 5
    python scripts/query_mysql.py search --keyword 营业收入 --limit 5
    python scripts/query_mysql.py sql --text "SELECT COUNT(*) FROM chunks"

连接参数与 load_mysql.py 一致：命令行 > 环境变量 > .env > 默认值。
加 --dry-run 只打印将要执行的 SQL，不连接 MySQL（Mac 端空库时也能调试）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.db import MySQLClient, TSAQueries


def _dump(rows: object, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2, default=str))
        return
    if isinstance(rows, dict):
        for k, v in rows.items():
            print(f"  {k:24s} {v}")
        return
    if not rows:
        print("(空结果)")
        return
    cols = list(rows[0].keys())
    print(" | ".join(cols))
    print("-" * min(120, sum(len(c) for c in cols) + 3 * len(cols)))
    for row in rows:
        cells = [str(row.get(c, ""))[:60].replace("\n", " ") for c in cols]
        print(" | ".join(cells))
    print(f"({len(rows)} 行)")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="TSA-Agent MySQL 查询")
    p.add_argument("--host", default=None)
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--user", default=None)
    p.add_argument("--password", default=None)
    p.add_argument("--db", default=None)
    p.add_argument("--dry-run", action="store_true", help="只打印 SQL，不连接 MySQL")
    p.add_argument("--json", action="store_true", help="以 JSON 输出")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("overview", help="各表行数统计")
    sub.add_parser("companies", help="公司列表")
    sub.add_parser("describe", help="查看表结构").add_argument("table")

    pr = sub.add_parser("reports", help="文档元信息")
    pr.add_argument("--stock-code")
    pr.add_argument("--company")
    pr.add_argument("--year", type=int)
    pr.add_argument("--doc-type")
    pr.add_argument("--limit", type=int, default=20)

    pc = sub.add_parser("chunks", help="检索 chunk")
    pc.add_argument("--stock-code")
    pc.add_argument("--company")
    pc.add_argument("--year", type=int)
    pc.add_argument("--doc-type")
    pc.add_argument("--section")
    pc.add_argument("--limit", type=int, default=10)

    ps = sub.add_parser("search", help="chunk 全文检索（ngram）")
    ps.add_argument("--keyword", required=True)
    ps.add_argument("--company")
    ps.add_argument("--year", type=int)
    ps.add_argument("--limit", type=int, default=10)

    pf = sub.add_parser("financial", help="结构化财务指标")
    pf.add_argument("--stock-code")
    pf.add_argument("--year", type=int)
    pf.add_argument("--indicator")
    pf.add_argument("--limit", type=int, default=50)

    psu = sub.add_parser("supply", help="供应链交易记录")
    psu.add_argument("--side", choices=["supplier", "customer"])
    psu.add_argument("--stock-code")
    psu.add_argument("--year", type=int)
    psu.add_argument("--related", action="store_true", help="仅关联交易")
    psu.add_argument("--limit", type=int, default=30)

    pa = sub.add_parser("announcements", help="公告台账")
    pa.add_argument("--stock-code")
    pa.add_argument("--doc-type")
    pa.add_argument("--year", type=int)
    pa.add_argument("--tier", type=int)
    pa.add_argument("--limit", type=int, default=20)

    sub.add_parser("violations", help="违规/问询公告").add_argument("--stock-code")

    pq = sub.add_parser("qa", help="评测 QA")
    pq.add_argument("--question-type")
    pq.add_argument("--difficulty")
    pq.add_argument("--limit", type=int, default=10)

    pqe = sub.add_parser("qa-evidence", help="题目及证据原文")
    pqe.add_argument("--qa-id", required=True)

    pe = sub.add_parser("experiments", help="实验运行记录")
    pe.add_argument("--experiment")
    pe.add_argument("--limit", type=int, default=20)

    psql = sub.add_parser("sql", help="执行自定义 SELECT")
    psql.add_argument("--text", required=True)
    return p


def main() -> None:
    args = build_parser().parse_args()
    overrides = {
        "host": args.host,
        "port": args.port,
        "user": args.user,
        "password": args.password,
        "database": args.db,
    }
    client = MySQLClient(dry_run=args.dry_run, **overrides)
    q = TSAQueries(client)
    cmd = args.cmd

    with q:
        if cmd == "overview":
            result = q.overview()
        elif cmd == "companies":
            result = q.distinct_companies()
        elif cmd == "describe":
            result = client.describe(args.table)
        elif cmd == "reports":
            result = q.reports(
                stock_code=args.stock_code, company=args.company,
                year=args.year, doc_type=args.doc_type, limit=args.limit,
            )
        elif cmd == "chunks":
            result = q.chunks(
                stock_code=args.stock_code, company=args.company,
                year=args.year, doc_type=args.doc_type,
                section=args.section, limit=args.limit,
            )
        elif cmd == "search":
            result = q.search_chunks(
                args.keyword, company=args.company, year=args.year, limit=args.limit,
            )
        elif cmd == "financial":
            result = q.financial_indicators(
                stock_code=args.stock_code, year=args.year,
                indicator=args.indicator, limit=args.limit,
            )
        elif cmd == "supply":
            result = q.supply_chain(
                side=args.side, stock_code=args.stock_code,
                year=args.year,
                is_related_party=1 if args.related else None,
                limit=args.limit,
            )
        elif cmd == "announcements":
            result = q.announcements(
                stock_code=args.stock_code, doc_type=args.doc_type,
                year=args.year, tier=args.tier, limit=args.limit,
            )
        elif cmd == "violations":
            result = q.violation_announcements(stock_code=args.stock_code)
        elif cmd == "qa":
            result = q.benchmark_qa(
                question_type=args.question_type,
                difficulty=args.difficulty, limit=args.limit,
            )
        elif cmd == "qa-evidence":
            result = q.qa_with_evidence(args.qa_id)
        elif cmd == "experiments":
            result = q.experiment_runs(experiment=args.experiment, limit=args.limit)
        elif cmd == "sql":
            sql = args.text.strip()
            if not sql.lower().startswith("select"):
                raise ValueError("sql 子命令仅允许 SELECT，写入请使用 scripts/load_mysql.py")
            result = client.query(sql)
        else:  # pragma: no cover
            raise ValueError(f"未知命令: {cmd}")

    if args.dry_run:
        print(f"[dry-run] 目标: {client.config.masked_dsn()}")
        for pv in client.previews:
            print("  SQL:", pv.format())
        return

    _dump(result, as_json=args.json)


if __name__ == "__main__":
    main()
