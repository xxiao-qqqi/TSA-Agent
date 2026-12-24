"""FastAPI 响应模型。

统一使用轻量信封：data 为业务数据，count 为条数，dry_run 标识是否仅预览，
sql_preview 在 dry_run 模式下给出将要执行的 SQL，方便 Mac 端无库开发调试。
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class DataResponse(BaseModel):
    """统一数据响应。"""

    data: Any = Field(description="业务数据（列表或单个对象）")
    count: int | None = Field(default=None, description="data 为列表时的条数")
    dry_run: bool = Field(default=False, description="是否处于仅预览 SQL 模式")
    sql_preview: list[str] = Field(
        default_factory=list,
        description="dry_run 模式下将要执行的 SQL（已填入参数，仅作展示）",
    )


class HealthResponse(BaseModel):
    """服务健康状态。"""

    status: str = "ok"
    dry_run: bool = False
    database: str = Field(description="脱敏后的连接串，不含密码")
    version: str = "0.1.0"


class ErrorResponse(BaseModel):
    """错误响应。"""

    detail: str
