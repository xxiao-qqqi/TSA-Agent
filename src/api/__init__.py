"""TSA-Agent FastAPI 查询接口包。

快速启动：
    uvicorn src.api.app:app --host 127.0.0.1 --port 8000
    python scripts/serve_api.py --dry-run   # 无 MySQL 时仅预览 SQL

程序化使用：
    from src.api import create_app
    app = create_app(dry_run=True)
"""
from src.api.app import app, create_app

__all__ = ["app", "create_app"]
