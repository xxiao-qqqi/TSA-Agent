"""FastAPI 查询接口冒烟测试（不依赖真实 MySQL，dry_run 模式）。

验证：
- 全部只读端点可正常路由并返回统一信封；
- dry_run 下 sql_preview 正确生成，参数化传参（注入字符串不拼进 SQL）；
- 参数校验（分页上下界、非法表名、空关键词）与白名单保护；
- CORS 头与 OpenAPI 文档可用。

运行：
    python experiments/smoke_api.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from src.api import create_app


def main() -> None:
    app = create_app(dry_run=True)
    client = TestClient(app)

    # 1. 服务元信息
    r = client.get("/health")
    assert r.status_code == 200, r.text
    assert r.json()["dry_run"] is True
    assert r.json()["status"] == "ok"

    r = client.get("/overview")
    assert r.status_code == 200
    assert len(r.json()["data"]) == 8  # 8 张业务表
    assert len(r.json()["sql_preview"]) == 8

    r = client.get("/meta/companies")
    assert r.status_code == 200
    assert "SELECT DISTINCT" in r.json()["sql_preview"][0]

    r = client.get("/meta/year-range", params={"table": "chunks"})
    assert r.status_code == 200
    assert "`chunks`" in r.json()["sql_preview"][0]

    # 2. 业务端点逐一验证 SQL 预览
    cases = [
        ("/reports", {"company": "紫光股份", "year": 2024, "limit": 5}, "`reports`", "紫光股份"),
        ("/reports/rpt-001", {}, "`reports`", "rpt-001"),
        ("/chunks", {"company": "紫光股份", "years": [2022, 2023], "limit": 10}, "`chunks`", "2022"),
        ("/chunks/search", {"keyword": "营业收入", "company": "紫光股份"}, "MATCH", "营业收入"),
        ("/financial-indicators", {"stock_code": "000938", "indicator": "营业收入"}, "`financial_indicators`", "000938"),
        ("/supply-chain", {"side": "supplier", "is_related_party": True}, "`supply_chain_records`", "supplier"),
        ("/announcements", {"doc_type": "annual_report", "tier": 1}, "`announcements`", "annual_report"),
        ("/announcements/violations", {"stock_code": "000938"}, "violation_announcement", "000938"),
        ("/benchmark-qa", {"difficulty": "hard"}, "`benchmark_qa`", "hard"),
        ("/benchmark-qa/q001/evidence", {}, "`qa_evidence`", "q001"),
        ("/benchmark-qa/q001/with-evidence", {}, "`qa_evidence`", "q001"),
        ("/experiment-runs", {"experiment": "rq2_temporal"}, "`experiment_runs`", "rq2_temporal"),
    ]
    for path, params, must_sql, must_param in cases:
        r = client.get(path, params=params)
        assert r.status_code == 200, f"{path}: {r.status_code} {r.text}"
        body = r.json()
        assert body["dry_run"] is True, path
        assert body["sql_preview"], f"{path} 缺少 SQL 预览"
        joined = " ".join(body["sql_preview"])
        assert must_sql in joined, f"{path} SQL 缺少 {must_sql}: {joined}"
        assert must_param in joined, f"{path} 参数 {must_param} 未填入预览: {joined}"
        assert "data" in body, path

    # 3. POST 批量取回证据原文
    r = client.post("/chunks/by-ids", json=["c001", "c002", "c003"])
    assert r.status_code == 200, r.text
    sql = r.json()["sql_preview"][0]
    assert sql.count("'c") == 3, sql

    # 4. schema 端点（白名单）
    r = client.get("/meta/schema/chunks")
    assert r.status_code == 200
    assert "information_schema.COLUMNS" in r.json()["sql_preview"][0]

    # 5. SQL 注入防护：恶意串只进 %s 参数，不拼进 SQL 模板
    evil = "x' OR 1=1 --"
    r = client.get("/chunks", params={"company": evil})
    assert r.status_code == 200
    assert "SELECT" in r.json()["sql_preview"][0]
    from src.db import TSAQueries

    q = TSAQueries(dry_run=True)
    q.chunks(company=evil)
    preview = q.client.previews[-1]
    assert "OR 1=1" not in preview.sql, preview.sql
    assert evil in preview.params

    # 6. 参数校验与错误处理
    assert client.get("/chunks", params={"limit": 0}).status_code == 422
    assert client.get("/chunks", params={"limit": 99999}).status_code == 422
    assert client.get("/chunks/search", params={"keyword": ""}).status_code == 422
    r = client.get("/meta/schema/nonexistent_table")
    assert r.status_code == 400, r.text
    assert "不允许访问的表" in r.json()["detail"]
    assert client.get("/meta/year-range", params={"table": "drop_table"}).status_code == 400
    assert client.get("/not-exist").status_code == 404

    # 7. OpenAPI 与 CORS
    assert client.get("/openapi.json").status_code == 200
    r = client.get("/health", headers={"Origin": "http://localhost:8501"})
    assert r.headers.get("access-control-allow-origin") == "*"

    print("OK: FastAPI 查询接口冒烟测试全部通过（%d 个端点用例）" % (len(cases) + 8))


if __name__ == "__main__":
    main()
