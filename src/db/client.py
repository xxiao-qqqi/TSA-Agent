"""MySQL 客户端：懒连接、上下文管理、参数化查询与 SQL 预览。

设计要点：
- 仅在真正执行 SQL 时才导入 pymysql 并建立连接，未装驱动或未连库时导入本模块不失败；
- 全部查询使用 %s 占位符传参，表名/列名走白名单校验，避免 SQL 注入；
- 支持 dry_run（仅返回将要执行的 SQL 与参数，不连库），方便 Mac 端无 MySQL 时开发调试。
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator, Sequence

from src.db.config import MySQLConfig

# schema.sql 中的全部业务表，用于标识符白名单校验
ALLOWED_TABLES = frozenset({
    "reports",
    "chunks",
    "financial_indicators",
    "supply_chain_records",
    "announcements",
    "benchmark_qa",
    "qa_evidence",
    "experiment_runs",
})


def _check_table(table: str) -> str:
    if table not in ALLOWED_TABLES:
        raise ValueError(f"不允许访问的表: {table!r}，仅支持 {sorted(ALLOWED_TABLES)}")
    return table


class SQLPreview:
    """dry_run 模式下记录一条待执行 SQL 及其参数。"""

    def __init__(self, sql: str, params: Sequence[Any] | None = None) -> None:
        self.sql = " ".join(sql.split())
        self.params = list(params or [])

    def format(self) -> str:
        rendered = self.sql
        for p in self.params:
            literal = f"'{p}'" if isinstance(p, str) else str(p)
            rendered = rendered.replace("%s", literal, 1)
        return rendered

    def __repr__(self) -> str:
        return f"SQLPreview(sql={self.sql!r}, params={self.params!r})"


class MySQLClient:
    """轻量 MySQL 查询客户端。

    用法：
        with MySQLClient() as db:
            rows = db.query("SELECT * FROM chunks WHERE year = %s", (2024,))
            one = db.query_one("SELECT ...", (...))
    """

    def __init__(
        self,
        config: MySQLConfig | None = None,
        *,
        dry_run: bool = False,
        **overrides: Any,
    ) -> None:
        if config is not None and overrides:
            raise ValueError("config 与显式连接参数不可同时传入")
        self.config = config or MySQLConfig.from_env(**overrides)
        self.dry_run = dry_run
        self._conn: Any = None
        self.previews: list[SQLPreview] = []

    # ------------------------------------------------------------------ #
    # 连接生命周期
    # ------------------------------------------------------------------ #
    def _connect(self) -> Any:
        if self._conn is not None:
            return self._conn
        try:
            import pymysql
            from pymysql.cursors import DictCursor
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "缺少 pymysql，请先安装 requirements-lite.txt 或 pip install pymysql"
            ) from exc
        self._conn = pymysql.connect(
            **self.config.pymysql_kwargs(),
            cursorclass=DictCursor,
        )
        return self._conn

    @property
    def connected(self) -> bool:
        return self._conn is not None and bool(getattr(self._conn, "open", False))

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

    def __enter__(self) -> "MySQLClient":
        if not self.dry_run:
            self._connect()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    @contextmanager
    def cursor(self) -> Iterator[Any]:
        conn = self._connect()
        cur = conn.cursor()
        try:
            yield cur
        finally:
            cur.close()

    # ------------------------------------------------------------------ #
    # 通用查询
    # ------------------------------------------------------------------ #
    def query(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        """执行 SELECT，返回 dict 列表（字段名为键）。"""
        params = list(params or [])
        if self.dry_run:
            self.previews.append(SQLPreview(sql, params))
            return []
        with self.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    def query_one(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        """执行 SELECT，返回首行或 None。"""
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def query_scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        """执行 SELECT，返回首行首列值（适合 COUNT / MAX 等聚合）。"""
        row = self.query_one(sql, params)
        return next(iter(row.values())) if row else None

    def query_df(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        """执行 SELECT，返回 pandas.DataFrame（延迟导入 pandas）。"""
        import pandas as pd

        return pd.DataFrame(self.query(sql, params))

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> int:
        """执行 INSERT / UPDATE / DELETE，返回受影响行数。"""
        params = list(params or [])
        if self.dry_run:
            self.previews.append(SQLPreview(sql, params))
            return 0
        with self.cursor() as cur:
            cur.execute(sql, params)
            return cur.rowcount

    def executemany(self, sql: str, seq_params: Sequence[Sequence[Any]]) -> int:
        """批量执行，返回受影响行数。"""
        if self.dry_run:
            for params in seq_params:
                self.previews.append(SQLPreview(sql, params))
            return 0
        with self.cursor() as cur:
            cur.executemany(sql, list(seq_params))
            return cur.rowcount

    # ------------------------------------------------------------------ #
    # 便捷元信息
    # ------------------------------------------------------------------ #
    def table_counts(self) -> dict[str, int]:
        """返回 8 张业务表的行数统计。"""
        out: dict[str, int] = {}
        for table in sorted(ALLOWED_TABLES):
            out[table] = int(self.query_scalar(f"SELECT COUNT(*) FROM `{table}`") or 0)
        return out

    def describe(self, table: str) -> list[dict[str, Any]]:
        """查看表结构（information_schema，表名走白名单）。"""
        return self.query(
            "SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE, COLUMN_COMMENT "
            "FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s "
            "ORDER BY ORDINAL_POSITION",
            (_check_table(table),),
        )
