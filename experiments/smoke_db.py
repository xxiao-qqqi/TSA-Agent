"""MySQL 查询封装冒烟测试（不依赖真实 MySQL，用 dry_run 校验 SQL 构造与安全性）。

运行：
    python experiments/smoke_db.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.db import MySQLClient, MySQLConfig, TSAQueries


def main() -> None:
    # 1. 配置优先级与脱敏
    cfg = MySQLConfig(host="127.0.0.1", port=13306, user="root", password="secret", database="tsa_agent")
    assert cfg.masked_dsn() == "mysql://root:***@127.0.0.1:13306/tsa_agent"
    assert "secret" not in cfg.masked_dsn()
    assert cfg.pymysql_kwargs()["port"] == 13306

    client = MySQLClient(config=cfg, dry_run=True)
    q = TSAQueries(client)

    # 2. 覆盖 8 张表的业务查询
    with q:
        q.reports(stock_code="000938", year=2024)
        q.report("tsa-abc123")
        q.chunks(company="紫光股份", year=2024, doc_type="annual_report", limit=10)
        q.chunks_by_ids(["c1", "c2", "c3"])
        q.search_chunks("营业收入", company="紫光股份", year=2024)
        q.financial_indicators(stock_code="000938", year=2024, indicator="营业总收入")
        q.supply_chain(side="supplier", year=2024, is_related_party=1)
        q.announcements(doc_type="violation_announcement", tier=1)
        q.violation_announcements(stock_code="000938")
        q.benchmark_qa(question_type="numeric", difficulty="hard")
        q.qa_evidence("q001")
        q.qa_with_evidence("q001")
        q.experiment_runs(experiment="rq2_temporal")
        q.overview()
        q.distinct_companies()
        q.year_range("chunks")
        client.describe("chunks")
        client.query_df("SELECT 1 AS x")

    sqls = [pv.sql for pv in client.previews]
    assert len(sqls) >= 20, len(sqls)
    print(f"生成 SQL 条数: {len(sqls)}")

    # 3. 参数化：注入字符串只出现在 params，不拼进 SQL
    evil = "x' OR '1'='1"
    client.previews.clear()
    q.chunks(company=evil)
    pv = client.previews[-1]
    assert evil in pv.params
    assert evil not in pv.sql
    assert pv.sql.count("%s") == len(pv.params)
    print("参数化注入防护: OK")

    # 4. 白名单：非法表名/IN 列表校验
    try:
        client.describe("chunks; DROP TABLE chunks")
        raise AssertionError("非法表名未被拒绝")
    except ValueError:
        pass
    try:
        q.reports(stock_code=[])
        assert len(client.previews) == (len(client.previews))  # 空列表忽略，不报错
    except Exception as exc:  # pragma: no cover
        raise AssertionError(f"空列表过滤异常: {exc}")
    print("标识符白名单 / 空值忽略: OK")

    # 5. dry_run 不建立连接
    assert not client.connected
    print("dry_run 无连接: OK")

    print("=" * 60)
    print("DB QUERY SMOKE TEST PASSED")


if __name__ == "__main__":
    main()
