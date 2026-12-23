"""结构化财务数据适配器：CSV / tushare / akshare 统一输出 dict，供图节点注入。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Protocol

from configs.data import DataConfig


class FinancialFetcher(Protocol):
    def __call__(self, question: str, **kwargs: Any) -> dict[str, Any]: ...


class CSVFinancialFetcher:
    """从本地 CSV 读取财务指标（列：stock_code, year, indicator, value, unit）。"""

    def __init__(self, path: str | Path):
        import pandas as pd

        self.path = Path(path)
        self.df = pd.read_csv(self.path, dtype={"stock_code": str})

    def __call__(self, question: str, stock_code: str = "", year: int | None = None, **_: Any) -> dict[str, Any]:
        df = self.df
        if stock_code:
            df = df[df["stock_code"].astype(str) == stock_code]
        if year is not None and "year" in df.columns:
            df = df[df["year"] == year]
        return {"source": str(self.path), "records": df.to_dict(orient="records")}


class TushareFetcher:
    """tushare 财务指标接口占位；需要 TUSHARE_TOKEN 与对应积分权限。"""

    def __init__(self, token_env: str = "TUSHARE_TOKEN"):
        token = os.getenv(token_env)
        if not token:
            raise RuntimeError(f"未设置环境变量 {token_env}")
        import tushare as ts

        self.pro = ts.pro_api(token)

    def __call__(self, question: str, stock_code: str = "", year: int | None = None, **_: Any) -> dict[str, Any]:
        if not stock_code:
            return {"source": "tushare", "records": [], "note": "请提供 stock_code"}
        period = f"{year}1231" if year else ""
        df = self.pro.fina_indicator(ts_code=f"{stock_code}.SH", period=period)
        return {"source": "tushare", "records": df.to_dict(orient="records") if df is not None else []}


def build_financial_fetcher(config: DataConfig | None = None) -> FinancialFetcher | None:
    """按 DataConfig.financial_provider 构建财务数据注入函数。"""
    cfg = config or DataConfig.from_yaml()
    provider = cfg.financial_provider
    if provider == "none":
        return None
    if provider == "csv":
        if cfg.financial_csv is None:
            raise ValueError("financial_provider=csv 时必须配置 financial_csv")
        return CSVFinancialFetcher(cfg.financial_csv)
    if provider == "tushare":
        return TushareFetcher(cfg.tushare_token_env)
    if provider == "akshare":
        raise NotImplementedError("akshare 适配器待实现：建议按 stock_code/year 封装 report FINANCIAL 类接口")
    raise ValueError(f"Unsupported financial_provider: {provider}")
