"""TSA-Agent MySQL 查询层（Mac 端基础功能）。

快速用法：
    from src.db import MySQLClient, TSAQueries

    with TSAQueries() as q:
        chunks = q.chunks(company="紫光股份", year=2024, doc_type="annual_report", limit=10)
        fin = q.financial_indicators(stock_code="000938", year=2024)

无 MySQL 时使用 dry_run 预览 SQL：
    q = TSAQueries(dry_run=True)
    q.chunks(company="紫光股份", year=2024)
    print(q.client.previews[-1].format())
"""
from src.db.client import ALLOWED_TABLES, MySQLClient, SQLPreview
from src.db.config import MySQLConfig, load_dotenv
from src.db.queries import TSAQueries

__all__ = [
    "MySQLClient",
    "MySQLConfig",
    "SQLPreview",
    "TSAQueries",
    "ALLOWED_TABLES",
    "load_dotenv",
]
