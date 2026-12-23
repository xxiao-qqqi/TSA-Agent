"""把 TSA-Agent 的采集/清洗产物导入 MySQL（幂等，可重复执行）。

读取产物：
- data/processed/manifest.json            -> reports、chunks
- data/processed/chunks.jsonl             -> chunks
- data/raw/financial/financial_indicators.csv -> financial_indicators
- data/processed/supply_chain/supply_chain_{suppliers,customers}.csv -> supply_chain_records
- data/raw/_meta/{annual_reports_selected,violations_selected}.csv -> announcements
- data/benchmark/qa_seed.jsonl (如有)     -> benchmark_qa、qa_evidence

用法：
    python scripts/load_mysql.py                 # 建库建表 + 导入全部
    python scripts/load_mysql.py --steps schema,supply_chain
    python scripts/load_mysql.py --only-chunks-limit 2000   # 冒烟测试

连接参数优先级：命令行 > 环境变量(MYSQL_HOST/MYSQL_PORT/MYSQL_USER/MYSQL_PASSWORD/MYSQL_DB) > .env > 默认值。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pymysql
from pymysql.cursors import DictCursor

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW = PROJECT_ROOT / "data" / "raw"
PROC = PROJECT_ROOT / "data" / "processed"
BENCH = PROJECT_ROOT / "data" / "benchmark"
SCHEMA_SQL = PROJECT_ROOT / "deploy" / "mysql" / "schema.sql"


def load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def to_bool(v: Any) -> int:
    s = str(v or "").strip().lower()
    return 1 if s in {"1", "true", "yes", "y", "是"} else 0


def to_float(v: Any) -> float | None:
    s = str(v or "").strip().replace(",", "")
    if s == "" or s.lower() in {"nan", "none", "--"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def to_int(v: Any) -> int | None:
    s = str(v or "").strip()
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def to_datetime(v: Any) -> str | None:
    s = str(v or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            dt = datetime.strptime(s.replace("Z", "+0000") if fmt.endswith("%z") else s, fmt)
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    # ISO with offset / microseconds
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def connect(args: argparse.Namespace, database: str | None, autocommit: bool = False) -> pymysql.connections.Connection:
    env = {**load_dotenv(PROJECT_ROOT / ".env"), **os.environ}
    host = args.host or env.get("MYSQL_HOST", "127.0.0.1")
    port = int(args.port or env.get("MYSQL_PORT", "3306"))
    user = args.user or env.get("MYSQL_USER", "root")
    password = args.password if args.password is not None else env.get("MYSQL_PASSWORD", "")
    return pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        charset="utf8mb4",
        autocommit=autocommit,
        cursorclass=DictCursor,
    )


def apply_schema(conn_args: argparse.Namespace, db: str) -> None:
    """创建数据库并执行 schema.sql 中的 DDL。"""
    server = connect(conn_args, database=None, autocommit=True)
    try:
        with server.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db}` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    finally:
        server.close()

    sql_text = SCHEMA_SQL.read_text(encoding="utf-8")
    # 去掉注释行，按行尾分号切分语句（DDL 中无字符串内分号）
    stmts: list[str] = []
    buf: list[str] = []
    for line in sql_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buf.append(line)
        if stripped.endswith(";"):
            stmts.append("\n".join(buf).rstrip(";"))
            buf = []
    conn = connect(conn_args, database=db, autocommit=True)
    try:
        with conn.cursor() as cur:
            for stmt in stmts:
                if stmt.strip().lower().startswith(("create database", "use ")):
                    continue
                cur.execute(stmt)
    finally:
        conn.close()
    print(f"[schema] applied {len(stmts)} statements to database `{db}`")


def batch_insert(cur, sql: str, rows: list[tuple], chunk_size: int = 1000) -> int:
    total = 0
    for i in range(0, len(rows), chunk_size):
        cur.executemany(sql, rows[i : i + chunk_size])
        total += len(rows[i : i + chunk_size])
    return total


# --------------------------------------------------------------------------- #
# 各表导入
# --------------------------------------------------------------------------- #
def load_announcements(conn, truncate: bool = False) -> int:
    rows_in: list[tuple] = []
    for fname, doc_type in (
        ("annual_reports_selected.csv", "annual_report"),
        ("violations_selected.csv", "violation_announcement"),
    ):
        for r in read_csv(RAW / "_meta" / fname):
            rows_in.append(
                (
                    doc_type,
                    r.get("code", "")[:6],
                    r.get("name", ""),
                    to_int(r.get("year")),
                    to_int(r.get("tier")),
                    (r.get("title") or "")[:500],
                    (r.get("announcement_date") or "")[:10] or None,
                    r.get("announcement_id") or None,
                    r.get("url") or None,
                    r.get("path") or None,
                    to_int(r.get("size")),
                    r.get("sha256") or None,
                    r.get("status") or "downloaded",
                    (r.get("error") or "")[:255],
                    datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                )
            )
    sql = """
        INSERT INTO announcements
        (doc_type, stock_code, company, year, tier, title, announcement_date, announcement_id,
         url, local_path, file_size, sha256, status, error, downloaded_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
          year=VALUES(year), tier=VALUES(tier), title=VALUES(title), announcement_date=VALUES(announcement_date),
          url=VALUES(url), local_path=VALUES(local_path), file_size=VALUES(file_size), sha256=VALUES(sha256),
          status=VALUES(status), error=VALUES(error), downloaded_at=VALUES(downloaded_at)
    """
    with conn.cursor() as cur:
        if truncate:
            cur.execute("DELETE FROM announcements")
        n = batch_insert(cur, sql, rows_in)
    conn.commit()
    print(f"[announcements] upsert {n} rows")
    return n


def load_reports_chunks(conn, limit: int | None = None) -> tuple[int, int]:
    manifest_path = PROC / "manifest.json"
    chunks_path = PROC / "chunks.jsonl"
    if not manifest_path.exists():
        print("[reports] manifest.json not found, skip")
        return 0, 0
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    # 下载台账补充 source_url / source_path
    ann_map: dict[str, dict[str, str]] = {}
    for r in read_csv(RAW / "_meta" / "annual_reports_selected.csv") + read_csv(RAW / "_meta" / "violations_selected.csv"):
        if r.get("sha256"):
            ann_map[r["sha256"]] = r

    report_rows: list[tuple] = []
    for rep in manifest.get("reports", []):
        src = ann_map.get(rep.get("sha256", ""), {})
        skipped = rep.get("skipped_pages") or []
        report_rows.append(
            (
                rep["report_id"],
                rep.get("stock_code") or rep.get("company", "")[:0] or "",
                rep.get("company") or rep.get("company_name") or "",
                rep.get("doc_type", "annual_report"),
                to_int(rep.get("year")),
                rep.get("source_file", ""),
                src.get("path") or None,
                src.get("url") or None,
                rep.get("sha256", ""),
                to_int(rep.get("page_count")) or 0,
                to_int(rep.get("parsed_pages")) or 0,
                json.dumps(skipped, ensure_ascii=False),
                rep.get("engine", ""),
                to_datetime(rep.get("parsed_at")),
            )
        )
    rep_sql = """
        INSERT INTO reports
        (report_id, stock_code, company, doc_type, year, source_file, source_path, source_url,
         sha256, page_count, parsed_pages, skipped_pages, engine, parsed_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
          company=VALUES(company), year=VALUES(year), source_path=VALUES(source_path), source_url=VALUES(source_url),
          page_count=VALUES(page_count), parsed_pages=VALUES(parsed_pages), skipped_pages=VALUES(skipped_pages),
          engine=VALUES(engine), parsed_at=VALUES(parsed_at)
    """

    chunk_rows: list[tuple] = []
    seen: set[str] = set()
    if chunks_path.exists():
        with chunks_path.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                c = json.loads(line)
                if c["chunk_id"] in seen:
                    continue
                seen.add(c["chunk_id"])
                meta = c.get("metadata")
                chunk_rows.append(
                    (
                        c["chunk_id"],
                        c.get("report_id") or "",
                        (c.get("stock_code") or "")[:6],
                        c.get("company") or c.get("company_name") or "",
                        c.get("doc_type") or "annual_report",
                        to_int(c.get("year")),
                        to_int(c.get("page")),
                        (c.get("section") or "")[:128],
                        to_int(c.get("chunk_index")) or 0,
                        to_int(c.get("char_start")) or 0,
                        to_int(c.get("char_end")) or 0,
                        c.get("text") or "",
                        json.dumps(meta, ensure_ascii=False) if meta else None,
                    )
                )
                if limit and len(chunk_rows) >= limit:
                    break

    chunk_sql = """
        INSERT INTO chunks
        (chunk_id, report_id, stock_code, company, doc_type, year, page, section,
         chunk_index, char_start, char_end, text, metadata)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
          report_id=VALUES(report_id), stock_code=VALUES(stock_code), company=VALUES(company),
          doc_type=VALUES(doc_type), year=VALUES(year), page=VALUES(page), section=VALUES(section),
          chunk_index=VALUES(chunk_index), char_start=VALUES(char_start), char_end=VALUES(char_end),
          text=VALUES(text), metadata=VALUES(metadata)
    """
    with conn.cursor() as cur:
        n_rep = batch_insert(cur, rep_sql, report_rows)
        n_chunk = batch_insert(cur, chunk_sql, chunk_rows, chunk_size=500)
    conn.commit()
    print(f"[reports] upsert {n_rep} rows")
    print(f"[chunks] upsert {n_chunk} rows")
    return n_rep, n_chunk


def load_financial(conn) -> int:
    path = RAW / "financial" / "financial_indicators.csv"
    rows = read_csv(path)
    if not rows:
        print("[financial] csv missing, skip")
        return 0
    data_in = [
        (
            r["stock_code"][:6],
            r.get("company", ""),
            to_int(r.get("year")),
            r.get("period", ""),
            (r.get("category") or "")[:32],
            (r.get("indicator") or "")[:64],
            to_float(r.get("value")),
            (r.get("unit") or "")[:16],
            (r.get("source") or "")[:64],
            to_datetime(r.get("fetched_at")),
        )
        for r in rows
    ]
    sql = """
        INSERT INTO financial_indicators
        (stock_code, company, year, period, category, indicator, value, unit, source, fetched_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
          company=VALUES(company), period=VALUES(period), category=VALUES(category),
          value=VALUES(value), unit=VALUES(unit), source=VALUES(source), fetched_at=VALUES(fetched_at)
    """
    with conn.cursor() as cur:
        n = batch_insert(cur, sql, data_in, chunk_size=500)
    conn.commit()
    print(f"[financial] upsert {n} rows")
    return n


def load_supply_chain(conn) -> int:
    files = [PROC / "supply_chain" / "supply_chain_suppliers.csv", PROC / "supply_chain" / "supply_chain_customers.csv"]
    data_in: list[tuple] = []
    for path in files:
        for r in read_csv(path):
            is_internal = to_bool(r.get("is_internal_related"))
            is_related = to_bool(r.get("is_related_party"))
            data_in.append(
                (
                    (r.get("side") or ("supplier" if "supplier" in path.name else "customer"))[:8],
                    to_int(r.get("year")) or 0,
                    (r.get("stock_code") or "")[:6],
                    r.get("stock_name", ""),
                    (r.get("industry_code_std") or "")[:16],
                    (r.get("industry_name_std") or "")[:128],
                    r.get("province", ""),
                    r.get("city", ""),
                    r.get("listing_status", ""),
                    (r.get("counterparty") or "")[:200],
                    (r.get("counterparty_stock_codes") or "")[:128],
                    (r.get("counterparty_hk_codes") or "")[:64],
                    (r.get("related_codes_raw") or "")[:128],
                    (r.get("related_codes") or "")[:128],
                    (r.get("related_hk_codes") or "")[:64],
                    to_float(r.get("amount_wan")),
                    to_float(r.get("ratio")),
                    is_internal,
                    to_bool(r.get("counterparty_listed")),
                    is_related,
                    (r.get("source_type") or "csmar_original")[:32],
                    to_int(r.get("source_row")),
                    r.get("source_file", ""),
                    to_int(r.get("page")),
                    (r.get("extraction_note") or "")[:255],
                )
            )
    if not data_in:
        print("[supply_chain] csv missing, skip")
        return 0
    sql = """
        INSERT INTO supply_chain_records
        (side, year, stock_code, stock_name, industry_code_std, industry_name_std, province, city,
         listing_status, counterparty, counterparty_stock_codes, counterparty_hk_codes, related_codes_raw,
         related_codes, related_hk_codes, amount_wan, ratio, is_internal_related, counterparty_listed,
         is_related_party, source_type, source_row, source_file, page, extraction_note)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
          stock_name=VALUES(stock_name), industry_code_std=VALUES(industry_code_std),
          industry_name_std=VALUES(industry_name_std), province=VALUES(province), city=VALUES(city),
          counterparty_stock_codes=VALUES(counterparty_stock_codes), counterparty_hk_codes=VALUES(counterparty_hk_codes),
          related_codes=VALUES(related_codes), amount_wan=VALUES(amount_wan), ratio=VALUES(ratio),
          is_internal_related=VALUES(is_internal_related), counterparty_listed=VALUES(counterparty_listed),
          is_related_party=VALUES(is_related_party), source_type=VALUES(source_type),
          source_row=VALUES(source_row), source_file=VALUES(source_file), page=VALUES(page),
          extraction_note=VALUES(extraction_note)
    """
    with conn.cursor() as cur:
        n = batch_insert(cur, sql, data_in, chunk_size=500)
    conn.commit()
    print(f"[supply_chain] upsert {n} rows")
    return n


def load_qa(conn) -> int:
    path = BENCH / "qa_seed.jsonl"
    if not path.exists():
        print("[qa] qa_seed.jsonl not found, skip")
        return 0
    items: list[tuple] = []
    evidence: list[tuple] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            q = json.loads(line)
            qa_id = q["qa_id"]
            ev = q.get("evidence_chunk_ids") or []
            items.append(
                (
                    qa_id,
                    q.get("question", ""),
                    q.get("answer", ""),
                    q.get("question_type", "factual"),
                    q.get("difficulty", "medium"),
                    q.get("source", ""),
                    json.dumps(ev, ensure_ascii=False),
                    json.dumps(q.get("metadata") or {}, ensure_ascii=False),
                )
            )
            evidence.extend((qa_id, cid) for cid in ev if cid)
    sql = """
        INSERT INTO benchmark_qa
        (qa_id, question, answer, question_type, difficulty, source, evidence_chunk_ids, metadata)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
          question=VALUES(question), answer=VALUES(answer), question_type=VALUES(question_type),
          difficulty=VALUES(difficulty), source=VALUES(source),
          evidence_chunk_ids=VALUES(evidence_chunk_ids), metadata=VALUES(metadata)
    """
    ev_sql = "INSERT IGNORE INTO qa_evidence (qa_id, chunk_id) VALUES (%s,%s)"
    with conn.cursor() as cur:
        n = batch_insert(cur, sql, items, chunk_size=500)
        ne = batch_insert(cur, ev_sql, evidence, chunk_size=1000)
    conn.commit()
    print(f"[qa] upsert {n} rows, evidence {ne} rows")
    return n


def print_stats(conn) -> None:
    tables = [
        "reports",
        "chunks",
        "financial_indicators",
        "supply_chain_records",
        "announcements",
        "benchmark_qa",
        "qa_evidence",
    ]
    print("\n=== MySQL 入库结果 ===")
    with conn.cursor() as cur:
        for t in tables:
            cur.execute(f"SELECT COUNT(*) AS c FROM `{t}`")
            print(f"  {t:24s} {cur.fetchone()['c']:>8d} rows")
        cur.execute(
            """SELECT doc_type, COUNT(*) AS n, MIN(year) AS y0, MAX(year) AS y1
               FROM reports GROUP BY doc_type ORDER BY doc_type"""
        )
        print("  reports by doc_type:")
        for r in cur.fetchall():
            print(f"    {r['doc_type']:16s} n={r['n']:>4d} years={r['y0']}~{r['y1']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host")
    parser.add_argument("--port")
    parser.add_argument("--user")
    parser.add_argument("--password")
    parser.add_argument("--db", default=os.environ.get("MYSQL_DB", "tsa_agent"))
    parser.add_argument(
        "--steps",
        default="schema,announcements,supply_chain,financial,reports,qa",
        help="comma separated: schema,announcements,supply_chain,financial,reports,qa",
    )
    parser.add_argument("--truncate-announcements", action="store_true")
    parser.add_argument("--only-chunks-limit", type=int, default=None, help="仅导入前 N 个 chunk（冒烟）")
    args = parser.parse_args()
    steps = {s.strip() for s in args.steps.split(",")}

    if "schema" in steps:
        apply_schema(args, args.db)

    conn = connect(args, database=args.db)
    try:
        if "announcements" in steps:
            load_announcements(conn, truncate=args.truncate_announcements)
        if "supply_chain" in steps:
            load_supply_chain(conn)
        if "financial" in steps:
            load_financial(conn)
        if "reports" in steps:
            load_reports_chunks(conn, limit=args.only_chunks_limit)
        if "qa" in steps:
            load_qa(conn)
        print_stats(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
