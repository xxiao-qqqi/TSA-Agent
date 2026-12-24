"""TSA-Agent FastAPI 查询接口。

基于 src.db.TSAQueries 暴露只读 REST API，覆盖 8 张业务表与全部业务查询。
设计要点：
- 只读：不提供写入/删表端点，过滤字段仍由 TSAQueries 白名单控制；
- dry_run：create_app(dry_run=True) 或环境变量 TSA_API_DRY_RUN=1 时仅生成 SQL 预览，
  不连接 MySQL，方便 Mac 端无库开发、联调前端与自动化测试；
- 统一响应信封 DataResponse，附带 count 与（dry_run 下的）sql_preview；
- 错误处理：参数/表名非法 → 400，缺驱动或连库失败 → 503，均不泄露凭据。

启动：
    uvicorn src.api.app:app --host 127.0.0.1 --port 8000
    python scripts/serve_api.py --dry-run
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src.api.deps import env_dry_run, get_queries
from src.api.schemas import DataResponse, ErrorResponse, HealthResponse
from src.db import TSAQueries

API_VERSION = "0.1.0"

# 复用的 Query 约束：限制单次返回量，避免大表全量拉取
Limit = Annotated[int, Query(ge=1, le=5000)]
Offset = Annotated[int, Query(ge=0)]
Year = Annotated[int | None, Query(description="报告期年份，如 2024")]
Years = Annotated[list[int] | None, Query(description="年份列表，如 ?years=2022&years=2023")]
StockCode = Annotated[str | None, Query(description="6 位股票代码，如 000938")]
Company = Annotated[str | None, Query(description="公司简称，如 紫光股份")]
DocType = Annotated[str | None, Query(description="文档类型，如 annual_report / violation_announcement")]
DocTypes = Annotated[list[str] | None, Query(description="文档类型列表")]
# 依赖别名须定义在模块级：配合 future annotations 时 FastAPI 在全局命名空间解析类型
Q = Annotated[TSAQueries, Depends(get_queries)]


def _envelope(data: Any, queries: TSAQueries, *, count: bool = True) -> DataResponse:
    """从查询结果构造统一响应；dry_run 下附带 SQL 预览。"""
    dry_run = queries.client.dry_run
    previews = [p.format() for p in queries.client.previews] if dry_run else []
    return DataResponse(
        data=data,
        count=len(data) if count and isinstance(data, list) else None,
        dry_run=dry_run,
        sql_preview=previews,
    )


def create_app(*, dry_run: bool | None = None) -> FastAPI:
    """创建 FastAPI 应用。dry_run=None 时从环境变量 TSA_API_DRY_RUN 读取。"""
    app = FastAPI(
        title="TSA-Agent Query API",
        description="面向上市公司年报时序/多智能体 RAG 系统的只读 MySQL 查询接口",
        version=API_VERSION,
        responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
    )
    app.state.dry_run = env_dry_run() if dry_run is None else dry_run

    # 允许前端（Streamlit / 本地静态页）跨域调用
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    # ------------------------------------------------------------------ #
    # 错误处理：不泄露连接凭据与驱动堆栈
    # ------------------------------------------------------------------ #
    @app.exception_handler(ValueError)
    async def _value_error(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(RuntimeError)
    async def _runtime_error(request: Request, exc: RuntimeError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    try:
        import pymysql
    except ImportError:  # pragma: no cover
        pymysql = None  # type: ignore[assignment]

    if pymysql is not None:

        @app.exception_handler(pymysql.MySQLError)
        async def _db_error(request: Request, exc: Exception) -> JSONResponse:
            return JSONResponse(
                status_code=503,
                content={"detail": f"数据库不可用或查询失败：{type(exc).__name__}"},
            )

    # ------------------------------------------------------------------ #
    # 服务元信息
    # ------------------------------------------------------------------ #
    @app.get("/health", response_model=HealthResponse, tags=["meta"])
    def health() -> HealthResponse:
        return HealthResponse(
            dry_run=bool(app.state.dry_run),
            database="(dry-run, no connection)" if app.state.dry_run else _masked_dsn(),
            version=API_VERSION,
        )

    @app.get("/overview", response_model=DataResponse, tags=["meta"])
    def overview(q: Q) -> DataResponse:
        """8 张业务表的行数统计。"""
        return _envelope(q.overview(), q, count=False)

    @app.get("/meta/companies", response_model=DataResponse, tags=["meta"])
    def companies(q: Q) -> DataResponse:
        """报告中出现过的公司简称去重清单。"""
        return _envelope(q.distinct_companies(), q)

    @app.get("/meta/year-range", response_model=DataResponse, tags=["meta"])
    def year_range(
        q: Q,
        table: Annotated[str, Query(description="表名，走白名单校验")] = "reports",
    ) -> DataResponse:
        """指定表的最小/最大年份。"""
        lo, hi = q.year_range(table)
        return _envelope({"min_year": lo, "max_year": hi}, q, count=False)

    @app.get("/meta/schema/{table}", response_model=DataResponse, tags=["meta"])
    def describe(table: str, q: Q) -> DataResponse:
        """查看表结构（information_schema，表名白名单）。"""
        return _envelope(q.client.describe(table), q)

    # ------------------------------------------------------------------ #
    # reports：文档元信息
    # ------------------------------------------------------------------ #
    @app.get("/reports", response_model=DataResponse, tags=["reports"])
    def reports(
        q: Q,
        limit: Limit = 100,
        offset: Offset = 0,
        stock_code: StockCode = None,
        company: Company = None,
        year: Year = None,
        doc_type: DocType = None,
        years: Years = None,
    ) -> DataResponse:
        return _envelope(
            q.reports(
                limit=limit, offset=offset, stock_code=stock_code, company=company,
                year=year, doc_type=doc_type, years=years,
            ),
            q,
        )

    @app.get("/reports/{report_id}", response_model=DataResponse, tags=["reports"])
    def report(report_id: str, q: Q) -> DataResponse:
        return _envelope(q.report(report_id), q, count=False)

    # ------------------------------------------------------------------ #
    # chunks：检索片段
    # ------------------------------------------------------------------ #
    @app.get("/chunks", response_model=DataResponse, tags=["chunks"])
    def chunks(
        q: Q,
        limit: Limit = 100,
        offset: Offset = 0,
        chunk_id: Annotated[str | None, Query()] = None,
        report_id: Annotated[str | None, Query()] = None,
        stock_code: StockCode = None,
        company: Company = None,
        year: Year = None,
        doc_type: DocType = None,
        section: Annotated[str | None, Query()] = None,
        years: Years = None,
        doc_types: DocTypes = None,
    ) -> DataResponse:
        return _envelope(
            q.chunks(
                limit=limit, offset=offset, chunk_id=chunk_id, report_id=report_id,
                stock_code=stock_code, company=company, year=year, doc_type=doc_type,
                section=section, years=years, doc_types=doc_types,
            ),
            q,
        )

    @app.post("/chunks/by-ids", response_model=DataResponse, tags=["chunks"])
    def chunks_by_ids(chunk_ids: list[str], q: Q) -> DataResponse:
        """按 chunk_id 批量取回证据原文。"""
        return _envelope(q.chunks_by_ids(chunk_ids), q)

    @app.get("/chunks/search", response_model=DataResponse, tags=["chunks"])
    def search_chunks(
        q: Q,
        keyword: Annotated[str, Query(min_length=1, description="检索关键词")],
        limit: Limit = 20,
        company: Company = None,
        year: Year = None,
        doc_type: DocType = None,
        stock_code: StockCode = None,
        years: Years = None,
    ) -> DataResponse:
        """基于 ngram 全文索引检索 chunk，按相关度排序（需 schema.sql 的全文索引）。"""
        return _envelope(
            q.search_chunks(
                keyword, limit=limit, company=company, year=year,
                doc_type=doc_type, stock_code=stock_code, years=years,
            ),
            q,
        )

    # ------------------------------------------------------------------ #
    # financial_indicators / supply_chain / announcements
    # ------------------------------------------------------------------ #
    @app.get("/financial-indicators", response_model=DataResponse, tags=["financial"])
    def financial_indicators(
        q: Q,
        limit: Limit = 200,
        offset: Offset = 0,
        stock_code: StockCode = None,
        company: Company = None,
        year: Year = None,
        indicator: Annotated[str | None, Query()] = None,
        category: Annotated[str | None, Query()] = None,
        years: Years = None,
        indicators: Annotated[list[str] | None, Query()] = None,
    ) -> DataResponse:
        return _envelope(
            q.financial_indicators(
                limit=limit, offset=offset, stock_code=stock_code, company=company,
                year=year, indicator=indicator, category=category, years=years,
                indicators=indicators,
            ),
            q,
        )

    @app.get("/supply-chain", response_model=DataResponse, tags=["supply-chain"])
    def supply_chain(
        q: Q,
        limit: Limit = 200,
        offset: Offset = 0,
        side: Annotated[str | None, Query(description="supplier / customer")] = None,
        stock_code: StockCode = None,
        year: Year = None,
        counterparty: Annotated[str | None, Query()] = None,
        source_type: Annotated[str | None, Query()] = None,
        is_related_party: Annotated[bool | None, Query()] = None,
        years: Years = None,
        sides: Annotated[list[str] | None, Query()] = None,
    ) -> DataResponse:
        return _envelope(
            q.supply_chain(
                limit=limit, offset=offset, side=side, stock_code=stock_code,
                year=year, counterparty=counterparty, source_type=source_type,
                is_related_party=is_related_party, years=years, sides=sides,
            ),
            q,
        )

    @app.get("/announcements", response_model=DataResponse, tags=["announcements"])
    def announcements(
        q: Q,
        limit: Limit = 100,
        offset: Offset = 0,
        doc_type: DocType = None,
        stock_code: StockCode = None,
        company: Company = None,
        year: Year = None,
        tier: Annotated[int | None, Query()] = None,
        status: Annotated[str | None, Query()] = None,
        years: Years = None,
        doc_types: DocTypes = None,
    ) -> DataResponse:
        return _envelope(
            q.announcements(
                limit=limit, offset=offset, doc_type=doc_type, stock_code=stock_code,
                company=company, year=year, tier=tier, status=status,
                years=years, doc_types=doc_types,
            ),
            q,
        )

    @app.get("/announcements/violations", response_model=DataResponse, tags=["announcements"])
    def violation_announcements(
        q: Q,
        stock_code: StockCode = None,
        years: Years = None,
    ) -> DataResponse:
        """违规/问询公告（RQ3 violation 专家数据源）。"""
        return _envelope(
            q.violation_announcements(stock_code=stock_code, years=years), q
        )

    # ------------------------------------------------------------------ #
    # benchmark_qa / qa_evidence / experiment_runs
    # ------------------------------------------------------------------ #
    @app.get("/benchmark-qa", response_model=DataResponse, tags=["benchmark"])
    def benchmark_qa(
        q: Q,
        limit: Limit = 100,
        offset: Offset = 0,
        qa_id: Annotated[str | None, Query()] = None,
        question_type: Annotated[str | None, Query()] = None,
        difficulty: Annotated[str | None, Query()] = None,
        source: Annotated[str | None, Query()] = None,
    ) -> DataResponse:
        return _envelope(
            q.benchmark_qa(
                limit=limit, offset=offset, qa_id=qa_id,
                question_type=question_type, difficulty=difficulty, source=source,
            ),
            q,
        )

    @app.get("/benchmark-qa/{qa_id}/evidence", response_model=DataResponse, tags=["benchmark"])
    def qa_evidence(qa_id: str, q: Q) -> DataResponse:
        """某道题关联的证据 chunk_id 列表。"""
        return _envelope(q.qa_evidence(qa_id), q)

    @app.get("/benchmark-qa/{qa_id}/with-evidence", response_model=DataResponse, tags=["benchmark"])
    def qa_with_evidence(qa_id: str, q: Q) -> DataResponse:
        """题目及其证据 chunk 原文（联表），供评测/展示使用。"""
        return _envelope(q.qa_with_evidence(qa_id), q, count=False)

    @app.get("/experiment-runs", response_model=DataResponse, tags=["benchmark"])
    def experiment_runs(
        q: Q,
        experiment: Annotated[str | None, Query()] = None,
        limit: Limit = 50,
    ) -> DataResponse:
        return _envelope(q.experiment_runs(experiment=experiment, limit=limit), q)

    return app


def _masked_dsn() -> str:
    """健康接口用的脱敏连接串，延迟读配置。"""
    from src.db import MySQLConfig

    return MySQLConfig.from_env().masked_dsn()


app = create_app()
