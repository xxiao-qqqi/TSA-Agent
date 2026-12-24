"""FastAPI 依赖注入：按请求生命周期提供 TSAQueries 实例。

- dry_run 由应用状态控制（create_app(dry_run=...)），默认读环境变量 TSA_API_DRY_RUN；
- 每个请求独立创建查询门面，请求结束关闭底层连接；
- 延迟导入 pymysql，未装驱动或未连库时导入本模块不失败。
"""
from __future__ import annotations

import os
from typing import Iterator

from fastapi import Request

from src.db import TSAQueries

TRUTHY = {"1", "true", "yes", "on"}


def env_dry_run() -> bool:
    """读取环境变量 TSA_API_DRY_RUN（默认 False，即真实连库）。"""
    return os.getenv("TSA_API_DRY_RUN", "").strip().lower() in TRUTHY


def get_queries(request: Request) -> Iterator[TSAQueries]:
    """返回一个按请求隔离的 TSAQueries，退出时关闭连接。"""
    dry_run = bool(getattr(request.app.state, "dry_run", False))
    queries = TSAQueries(dry_run=dry_run)
    try:
        yield queries
    finally:
        queries.client.close()
