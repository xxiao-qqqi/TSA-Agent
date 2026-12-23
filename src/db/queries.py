"""面向 TSA-Agent 8 张表的业务查询封装。

所有方法都基于 MySQLClient 的参数化查询，过滤字段白名单化，
供 FastAPI / Streamlit 等 Mac 端基础功能直接调用，也可在 Windows 端查完整库。
"""
from __future__ import annotations

from typing import Any, Sequence

from src.db.client import MySQLClient, _check_table


def _where(
    filters: dict[str, Any],
    allowed: dict[str, str],
) -> tuple[str, list[Any]]:
    """把过滤字典转成安全的 WHERE 子句与参数列表。

    allowed: {参数名: "列名 比较符"}，如 {"year": "year = %s", "company": "company = %s"}。
    值为 None 或空序列的过滤项自动忽略。
    """
    clauses: list[str] = []
    params: list[Any] = []
    for key, expr in allowed.items():
        value = filters.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, (list, tuple, set)):
            values = list(value)
            if not values:
                continue
            placeholders = ", ".join(["%s"] * len(values))
            col = expr.split()[0]
            clauses.append(f"`{col}` IN ({placeholders})")
            params.extend(values)
        else:
            clauses.append(expr)
            params.append(value)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def _paginate(sql: str, params: list[Any], limit: int | None, offset: int) -> tuple[str, list[Any]]:
    if limit is not None:
        sql += " LIMIT %s OFFSET %s"
        params.extend([int(limit), int(offset)])
    return sql, params


class TSAQueries:
    """TSA-Agent 数据查询门面，持有可复用的 MySQLClient。"""

    def __init__(self, client: MySQLClient | None = None, **client_kwargs: Any) -> None:
        self.client = client or MySQLClient(**client_kwargs)

    def __enter__(self) -> "TSAQueries":
        self.client.__enter__()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.client.__exit__(exc_type, exc, tb)

    # ------------------------------------------------------------------ #
    # reports：文档元信息
    # ------------------------------------------------------------------ #
    _REPORT_FILTERS = {
        "stock_code": "`stock_code` = %s",
        "company": "`company` = %s",
        "year": "`year` = %s",
        "doc_type": "`doc_type` = %s",
        "years": "`year`",
    }

    def reports(
        self,
        *,
        limit: int | None = 100,
        offset: int = 0,
        **filters: Any,
    ) -> list[dict[str, Any]]:
        where, params = _where(filters, self._REPORT_FILTERS)
        sql, params = _paginate(
            "SELECT * FROM `reports`" + where + " ORDER BY `year` DESC, `stock_code`",
            params, limit, offset,
        )
        return self.client.query(sql, params)

    def report(self, report_id: str) -> dict[str, Any] | None:
        return self.client.query_one(
            "SELECT * FROM `reports` WHERE `report_id` = %s", (report_id,)
        )

    # ------------------------------------------------------------------ #
    # chunks：检索片段（含元数据过滤与全文检索）
    # ------------------------------------------------------------------ #
    _CHUNK_FILTERS = {
        "chunk_id": "`chunk_id` = %s",
        "report_id": "`report_id` = %s",
        "stock_code": "`stock_code` = %s",
        "company": "`company` = %s",
        "year": "`year` = %s",
        "doc_type": "`doc_type` = %s",
        "section": "`section` = %s",
        "years": "`year`",
        "doc_types": "`doc_type`",
    }

    def chunks(
        self,
        *,
        limit: int | None = 100,
        offset: int = 0,
        **filters: Any,
    ) -> list[dict[str, Any]]:
        """按元数据过滤检索 chunk，字段与检索层 Chunk 一致。"""
        where, params = _where(filters, self._CHUNK_FILTERS)
        sql, params = _paginate(
            "SELECT `chunk_id`, `report_id`, `stock_code`, `company`, `doc_type`, "
            "`year`, `page`, `section`, `chunk_index`, `text`, `metadata` "
            "FROM `chunks`" + where + " ORDER BY `report_id`, `chunk_index`",
            params, limit, offset,
        )
        return self.client.query(sql, params)

    def chunks_by_ids(self, chunk_ids: Sequence[str]) -> list[dict[str, Any]]:
        """按 chunk_id 批量取回证据原文（对应 qa_evidence / citations）。"""
        ids = list(chunk_ids)
        if not ids:
            return []
        placeholders = ", ".join(["%s"] * len(ids))
        return self.client.query(
            "SELECT * FROM `chunks` WHERE `chunk_id` IN (" + placeholders + ")",
            ids,
        )

    def search_chunks(
        self,
        keyword: str,
        *,
        limit: int = 20,
        **filters: Any,
    ) -> list[dict[str, Any]]:
        """基于 ngram 全文索引（MATCH AGAINST）检索 chunk，按相关度排序。

        需要 schema.sql 建的 FULLTEXT KEY ft_chunks_text；未建全文索引时会抛错。
        """
        where, params = _where(filters, self._CHUNK_FILTERS)
        conjunction = " AND " if where else " WHERE "
        sql = (
            "SELECT `chunk_id`, `report_id`, `company`, `doc_type`, `year`, `page`, "
            "`section`, `text`, "
            "MATCH(`text`) AGAINST (%s IN NATURAL LANGUAGE MODE) AS `relevance` "
            "FROM `chunks`" + where + conjunction
            + "MATCH(`text`) AGAINST (%s IN NATURAL LANGUAGE MODE) "
            + "ORDER BY `relevance` DESC LIMIT %s"
        )
        return self.client.query(sql, [keyword, *params, keyword, limit])

    # ------------------------------------------------------------------ #
    # financial_indicators：结构化财务指标
    # ------------------------------------------------------------------ #
    _FINANCIAL_FILTERS = {
        "stock_code": "`stock_code` = %s",
        "company": "`company` = %s",
        "year": "`year` = %s",
        "indicator": "`indicator` = %s",
        "category": "`category` = %s",
        "years": "`year`",
        "indicators": "`indicator`",
    }

    def financial_indicators(
        self,
        *,
        limit: int | None = 1000,
        offset: int = 0,
        **filters: Any,
    ) -> list[dict[str, Any]]:
        where, params = _where(filters, self._FINANCIAL_FILTERS)
        sql, params = _paginate(
            "SELECT `stock_code`, `company`, `year`, `period`, `category`, "
            "`indicator`, `value`, `unit`, `source` "
            "FROM `financial_indicators`" + where
            + " ORDER BY `stock_code`, `year`, `indicator`",
            params, limit, offset,
        )
        return self.client.query(sql, params)

    # ------------------------------------------------------------------ #
    # supply_chain_records：供应链交易记录
    # ------------------------------------------------------------------ #
    _SUPPLY_FILTERS = {
        "side": "`side` = %s",
        "stock_code": "`stock_code` = %s",
        "year": "`year` = %s",
        "counterparty": "`counterparty` = %s",
        "source_type": "`source_type` = %s",
        "is_related_party": "`is_related_party` = %s",
        "years": "`year`",
        "sides": "`side`",
    }

    def supply_chain(
        self,
        *,
        limit: int | None = 500,
        offset: int = 0,
        **filters: Any,
    ) -> list[dict[str, Any]]:
        where, params = _where(filters, self._SUPPLY_FILTERS)
        sql, params = _paginate(
            "SELECT `side`, `year`, `stock_code`, `stock_name`, `counterparty`, "
            "`amount_wan`, `ratio`, `is_related_party`, `source_type`, `page` "
            "FROM `supply_chain_records`" + where
            + " ORDER BY `year` DESC, `stock_code`, `side`, `amount_wan` DESC",
            params, limit, offset,
        )
        return self.client.query(sql, params)

    # ------------------------------------------------------------------ #
    # announcements：公告台账
    # ------------------------------------------------------------------ #
    _ANN_FILTERS = {
        "doc_type": "`doc_type` = %s",
        "stock_code": "`stock_code` = %s",
        "company": "`company` = %s",
        "year": "`year` = %s",
        "tier": "`tier` = %s",
        "status": "`status` = %s",
        "years": "`year`",
        "doc_types": "`doc_type`",
    }

    def announcements(
        self,
        *,
        limit: int | None = 100,
        offset: int = 0,
        **filters: Any,
    ) -> list[dict[str, Any]]:
        where, params = _where(filters, self._ANN_FILTERS)
        sql, params = _paginate(
            "SELECT * FROM `announcements`" + where
            + " ORDER BY `announcement_date` DESC, `stock_code`",
            params, limit, offset,
        )
        return self.client.query(sql, params)

    def violation_announcements(
        self, *, stock_code: str | None = None, years: Sequence[int] | None = None
    ) -> list[dict[str, Any]]:
        """违规/问询公告的便捷入口（RQ3 violation 专家数据源）。"""
        return self.announcements(
            doc_type="violation_announcement",
            stock_code=stock_code,
            years=list(years) if years else None,
        )

    # ------------------------------------------------------------------ #
    # benchmark_qa + qa_evidence：评测集与证据
    # ------------------------------------------------------------------ #
    _QA_FILTERS = {
        "qa_id": "`qa_id` = %s",
        "question_type": "`question_type` = %s",
        "difficulty": "`difficulty` = %s",
        "source": "`source` = %s",
    }

    def benchmark_qa(
        self, *, limit: int | None = 100, offset: int = 0, **filters: Any
    ) -> list[dict[str, Any]]:
        where, params = _where(filters, self._QA_FILTERS)
        sql, params = _paginate(
            "SELECT * FROM `benchmark_qa`" + where + " ORDER BY `qa_id`",
            params, limit, offset,
        )
        return self.client.query(sql, params)

    def qa_evidence(self, qa_id: str) -> list[str]:
        """返回某道题关联的证据 chunk_id 列表。"""
        rows = self.client.query(
            "SELECT `chunk_id` FROM `qa_evidence` WHERE `qa_id` = %s ORDER BY `chunk_id`",
            (qa_id,),
        )
        return [r["chunk_id"] for r in rows]

    def qa_with_evidence(self, qa_id: str) -> dict[str, Any] | None:
        """返回题目及其证据 chunk 原文，供评测/展示使用。"""
        qa = self.client.query_one(
            "SELECT * FROM `benchmark_qa` WHERE `qa_id` = %s", (qa_id,)
        )
        if qa is None and not self.client.dry_run:
            return None
        evidence = self.client.query(
            "SELECT c.`chunk_id`, c.`text`, c.`company`, c.`year`, c.`page`, c.`section` "
            "FROM `qa_evidence` e JOIN `chunks` c ON c.`chunk_id` = e.`chunk_id` "
            "WHERE e.`qa_id` = %s ORDER BY c.`chunk_id`",
            (qa_id,),
        )
        if qa is not None:
            qa["evidence"] = evidence
            return qa
        return None

    # ------------------------------------------------------------------ #
    # experiment_runs：实验指标留档
    # ------------------------------------------------------------------ #
    def experiment_runs(
        self, *, experiment: str | None = None, limit: int | None = 50
    ) -> list[dict[str, Any]]:
        where, params = _where(
            {"experiment": experiment}, {"experiment": "`experiment` = %s"}
        )
        sql, params = _paginate(
            "SELECT * FROM `experiment_runs`" + where + " ORDER BY `created_at` DESC",
            params, limit, 0,
        )
        return self.client.query(sql, params)

    # ------------------------------------------------------------------ #
    # 统计概览
    # ------------------------------------------------------------------ #
    def overview(self) -> dict[str, int]:
        return self.client.table_counts()

    def distinct_companies(self) -> list[str]:
        rows = self.client.query(
            "SELECT DISTINCT `company` FROM `reports` "
            "WHERE `company` <> '' ORDER BY `company`"
        )
        return [r["company"] for r in rows]

    def year_range(self, table: str = "reports") -> tuple[int | None, int | None]:
        _check_table(table)
        row = self.client.query_one(
            f"SELECT MIN(`year`) AS `min_y`, MAX(`year`) AS `max_y` FROM `{table}` "
            "WHERE `year` IS NOT NULL"
        )
        if not row:
            return None, None
        return row["min_y"], row["max_y"]


__all__ = ["TSAQueries", "MySQLClient", "MySQLConfig"]
