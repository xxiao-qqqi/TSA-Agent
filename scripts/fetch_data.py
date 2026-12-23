"""TSA-Agent 数据采集脚本（2020–2024，11 家公司）。

数据来源：
- 巨潮资讯网（cninfo）：年报 PDF、违规/问询类临时公告 PDF
- akshare（东方财富财务摘要）：结构化财务指标

用法：
    python scripts/fetch_data.py --steps all
    python scripts/fetch_data.py --steps meta,annual,violations,financial

特性：断点续传（已存在且非空即跳过）、限速串行、失败重试、下载日志与 sha256。
产物目录：
    data/raw/annual_reports/{year}/{code}_{name}_{year}年报.pdf
    data/raw/violations/{code}_{name}_{year}_违规处罚_{short}.pdf
    data/raw/financial/financial_indicators.csv
    data/raw/_meta/announcements_{code}.json
    data/raw/_meta/download_log.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
META_DIR = RAW_DIR / "_meta"
ANNUAL_DIR = RAW_DIR / "annual_reports"
VIOLATION_DIR = RAW_DIR / "violations"
FINANCIAL_DIR = RAW_DIR / "financial"

TARGET_YEARS = [2020, 2021, 2022, 2023, 2024]
ANNOUNCE_DATE_RANGE = "2020-01-01~2026-06-30"

STOCKS: list[tuple[str, str]] = [
    ("002657", "中科金财"),
    ("300231", "银信科技"),
    ("002307", "北新路桥"),
    ("000938", "紫光股份"),
    ("688425", "铁建重工"),
    ("002296", "辉煌科技"),
    ("000533", "顺钠股份"),
    ("000679", "大连友谊"),
    ("002721", "金一文化"),
    ("300058", "蓝色光标"),
    ("601231", "环旭电子"),
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Referer": "http://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search",
}

CNINFO_QUERY = "http://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_TOPSEARCH = "http://www.cninfo.com.cn/new/information/topSearch/query"
CNINFO_STATIC = "https://static.cninfo.com.cn/"  # HTTP 会被返回 403，必须使用 HTTPS

VIOLATION_RE = re.compile(
    r"(行政处罚|处罚|警示函|监管函|监管措施|通报批评|公开谴责|纪律处分|监管警示|"
    r"市场禁入|立案|问询函|关注函|监管工作函|监管问询|违规|诉讼|仲裁|事先告知|监管决定|监管关注)"
)
VIOLATION_EXCLUDE_RE = re.compile(
    r"(年度报告|半年度报告|季度报告|报告摘要|法律意见|审计报告|募集资金|独立董事|监事会|"
    r"董事会决议|股东大会决议|股权激励|回购|减持|增持|股份质押|对外担保|会计师|内部控制|"
    r"社会责任|业绩预告|业绩快报|投资者关系|公司章程|议事规则|换届|选举|聘任|辞职|"
    r"补充更正|更正公告|延期|高管|持股变动|关联交易公告)"
)
VIOLATION_TIER1_RE = re.compile(
    r"(行政处罚|处罚|警示函|监管函|监管措施|通报批评|公开谴责|纪律处分|监管警示|市场禁入|立案|"
    r"事先告知|监管决定|监管关注)"
)
VIOLATION_TIER2_RE = re.compile(r"(问询函|关注函|监管工作函|监管问询)")
VIOLATION_TIER3_RE = re.compile(r"(诉讼|仲裁|违规)")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_title(title: str) -> str:
    title = re.sub(r"</?em>", "", title or "")
    title = title.replace("\u3000", " ").strip()
    return re.sub(r"\s+", " ", title)


def load_json(path: Path, default: Any) -> Any:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return default
    return default


def save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


class Downloader:
    def __init__(self, session: requests.Session | None = None) -> None:
        self.s = session or requests.Session()
        self.s.headers.update(HEADERS)
        try:  # 预热首页，降低 topSearch 偶发连接重置概率
            self.s.get("http://www.cninfo.com.cn/new/index", timeout=15)
        except Exception:  # noqa: BLE001
            pass
        self.log: list[dict[str, Any]] = load_json(META_DIR / "download_log.json", [])
        self._log_keys = {
            (e.get("type"), e.get("code"), e.get("year"), e.get("url")) for e in self.log
        }

    def record(self, entry: dict[str, Any]) -> None:
        self.log.append(entry)
        self._save_log()

    def _save_log(self) -> None:
        save_json(META_DIR / "download_log.json", self.log)

    def get_json(self, url: str, *, method: str = "GET", data: dict | None = None, retries: int = 5) -> Any:
        last: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                if method == "POST":
                    r = self.s.post(url, data=data, timeout=25)
                else:
                    r = self.s.get(url, timeout=25)
                r.raise_for_status()
                return r.json()
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(2.0 * attempt)
                try:  # 连接被重置后重新预热会话
                    self.s.close()
                    self.s = requests.Session()
                    self.s.headers.update(HEADERS)
                    self.s.get("http://www.cninfo.com.cn/new/index", timeout=15)
                except Exception:  # noqa: BLE001
                    pass
        raise RuntimeError(f"request failed after {retries} tries: {url}: {last}")

    def download_pdf(self, url: str, dest: Path, *, min_size: int = 20_000, retries: int = 3) -> dict[str, Any]:
        """下载 PDF 到 dest；返回 {status, size, sha256, error}。已存在且合法则跳过。"""
        if dest.exists() and dest.stat().st_size >= min_size:
            data = dest.read_bytes()
            if data[:5] == b"%PDF-":
                return {
                    "status": "skipped_existing",
                    "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "error": "",
                }
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        last_err = ""
        for attempt in range(1, retries + 1):
            try:
                with self.s.get(url, stream=True, timeout=90) as r:
                    r.raise_for_status()
                    with tmp.open("wb") as f:
                        for chunk in r.iter_content(chunk_size=1 << 16):
                            if chunk:
                                f.write(chunk)
                data = tmp.read_bytes()
                if not data.startswith(b"%PDF-"):
                    raise ValueError("response is not a PDF")
                if len(data) < min_size:
                    raise ValueError(f"file too small: {len(data)} bytes")
                tmp.replace(dest)
                return {
                    "status": "downloaded",
                    "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "error": "",
                }
            except Exception as exc:  # noqa: BLE001
                last_err = f"{type(exc).__name__}: {exc}"
                tmp.unlink(missing_ok=True)
                time.sleep(2.0 * attempt + random.random())
        return {"status": "failed", "size": 0, "sha256": "", "error": last_err}

    # ---------------- cninfo metadata ---------------- #
    def fetch_org_id(self, code: str) -> str:
        data = self.get_json(CNINFO_TOPSEARCH, method="POST", data={"keyWord": code, "maxNum": "10"})
        if not data:
            raise RuntimeError(f"cninfo topSearch empty for {code}")
        for item in data:
            if str(item.get("code")) == code and str(item.get("type")) in {"shj", "szse", "bj"}:
                return str(item["orgId"])
        return str(data[0]["orgId"])

    def fetch_announcements(self, code: str, name: str, refresh: bool = False) -> list[dict[str, Any]]:
        cache = META_DIR / f"announcements_{code}.json"
        if cache.exists() and not refresh:
            cached = load_json(cache, {})
            if cached.get("announcements"):
                return cached["announcements"]

        org_id = self.fetch_org_id(code)
        time.sleep(0.3)
        items: list[dict[str, Any]] = []
        page = 1
        total_pages = 1
        while page <= total_pages:
            payload = {
                "pageNum": str(page),
                "pageSize": "30",
                "column": "szse",
                "tabName": "fulltext",
                "plate": "",
                "stock": f"{code},{org_id}",
                "searchkey": "",
                "secid": "",
                "category": "",
                "trade": "",
                "seDate": ANNOUNCE_DATE_RANGE,
                "sortName": "",
                "sortType": "",
                "isHLtitle": "true",
            }
            j = self.get_json(CNINFO_QUERY, method="POST", data=payload)
            anns = j.get("announcements") or []
            total_pages = int(j.get("totalpages") or 0) or 1
            for a in anns:
                items.append(
                    {
                        "announcementId": a.get("announcementId"),
                        "title": clean_title(str(a.get("announcementTitle") or "")),
                        "time_ms": a.get("announcementTime"),
                        "url": a.get("adjunctUrl"),
                        "announcementTime": datetime.fromtimestamp(
                            (a.get("announcementTime") or 0) / 1000, tz=timezone.utc
                        ).strftime("%Y-%m-%d"),
                        "columnId": a.get("columnId"),
                    }
                )
            page += 1
            time.sleep(0.35)
        save_json(cache, {"code": code, "name": name, "org_id": org_id, "fetched_at": now_iso(), "announcements": items})
        print(f"  [meta] {code} {name}: {len(items)} announcements, {total_pages} pages", flush=True)
        return items


# --------------------------------------------------------------------------- #
# 选择规则
# --------------------------------------------------------------------------- #
def select_annual(announcements: list[dict[str, Any]], year: int) -> dict[str, Any] | None:
    # 标题可能带公司全称前缀，如"中国铁建重工集团股份有限公司2021年年度报告"，
    # 因此不锚定开头，要求以"年年度报告"（可带括号后缀）结尾，避免误选摘要/英文版/更正公告。
    pat = re.compile(rf"{year}年年度报告(?:[（(][^）)]*[）)])?$")
    excluded = ("摘要", "英文", "English", "取消", "已取消", "更正公告", "补充公告")
    cands: list[tuple[int, int, dict[str, Any]]] = []
    for a in announcements:
        title = a["title"].strip()
        if not pat.search(title) or any(k in title for k in excluded):
            continue
        relax = 1 if any(k in title for k in ("更新后", "修订", "更正后", "补充")) else 0
        cands.append((relax, int(a.get("time_ms") or 0), a))
    if not cands:
        return None
    # 优先正式版（relax=0），同优先级取最新披露
    cands.sort(key=lambda x: (x[0], -x[1]))
    return cands[0][2]


def select_violations(
    announcements: list[dict[str, Any]], code: str, max_items: int = 10
) -> list[tuple[int, dict[str, Any]]]:
    picked: list[tuple[int, dict[str, Any]]] = []
    for a in announcements:
        title = a["title"]
        if not VIOLATION_RE.search(title):
            continue
        if VIOLATION_EXCLUDE_RE.search(title):
            continue
        if "摘要" in title or "英文" in title:
            continue
        if VIOLATION_TIER1_RE.search(title):
            tier = 1
        elif VIOLATION_TIER2_RE.search(title):
            tier = 2
        elif VIOLATION_TIER3_RE.search(title):
            tier = 3
        else:
            continue
        # 与本上市公司自身相关的优先（大部分公告标题都含公司名或"公司"）
        picked.append((tier, a))
    picked.sort(key=lambda x: (x[0], -int(x[1].get("time_ms") or 0)))
    return picked[:max_items]


def shorten_title(title: str, code: str, name: str) -> str:
    t = title
    for token in ("关于", "公司", "本公司", "及", "的公告", "公告", "回复", "（", "）", "(", ")"):
        t = t.replace(token, "")
    t = t.replace(name, "")
    t = code + t
    t = re.sub(r"[\s\\/:*?\"<>|,，。；;、]+", "", t)
    return t[:26] or "违规公告"


# --------------------------------------------------------------------------- #
# 采集步骤
# --------------------------------------------------------------------------- #
def step_meta(refresh: bool = False) -> dict[str, list[dict[str, Any]]]:
    dl = Downloader()
    out: dict[str, list[dict[str, Any]]] = {}
    for code, name in STOCKS:
        out[code] = dl.fetch_announcements(code, name, refresh=refresh)
    return out


def step_annual(meta: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    dl = Downloader()
    summary: dict[str, Any] = {"downloaded": 0, "skipped": 0, "failed": 0, "missing": [], "items": []}
    total = len(STOCKS) * len(TARGET_YEARS)
    done = 0
    for code, name in STOCKS:
        for year in TARGET_YEARS:
            done += 1
            a = select_annual(meta.get(code, []), year)
            if a is None:
                summary["missing"].append({"code": code, "name": name, "year": year, "reason": "no_announcement"})
                print(f"[{done}/{total}] MISSING {code} {name} {year} 年报（未检索到公告）", flush=True)
                continue
            url = CNINFO_STATIC + str(a["url"]).lstrip("/")
            dest = ANNUAL_DIR / str(year) / f"{code}_{name}_{year}年报.pdf"
            res = dl.download_pdf(url, dest)
            status = res["status"]
            if status == "failed":
                summary["failed"] += 1
            elif status == "downloaded":
                summary["downloaded"] += 1
            else:
                summary["skipped"] += 1
            summary["items"].append(
                {
                    "type": "annual_report",
                    "code": code,
                    "name": name,
                    "year": year,
                    "title": a["title"],
                    "announcement_date": a.get("announcementTime", ""),
                    "announcement_id": a.get("announcementId"),
                    "url": url,
                    "path": str(dest.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                    **res,
                }
            )
            print(
                f"[{done}/{total}] {status:16s} {code} {name} {year} {res['size']/1e6:.1f}MB {res['error']}",
                flush=True,
            )
            if status == "downloaded":
                time.sleep(1.1 + random.random() * 0.6)
    save_json(META_DIR / "annual_reports_selected.json", summary)
    _write_csv(
        META_DIR / "annual_reports_selected.csv",
        summary["items"],
        ["type", "code", "name", "year", "title", "announcement_date", "announcement_id", "url", "path", "status", "size", "sha256", "error"],
    )
    return summary


def step_violations(meta: dict[str, list[dict[str, Any]]], max_per_company: int = 10) -> dict[str, Any]:
    dl = Downloader()
    items: list[dict[str, Any]] = []
    summary: dict[str, Any] = {"downloaded": 0, "skipped": 0, "failed": 0}
    selected_total = 0
    for code, name in STOCKS:
        picked = select_violations(meta.get(code, []), code, max_items=max_per_company)
        print(f"  [violations] {code} {name}: selected {len(picked)}", flush=True)
        for tier, a in picked:
            selected_total += 1
            year = (a.get("announcementTime") or "0000")[:4]
            short = shorten_title(a["title"], code, name)
            dest = VIOLATION_DIR / f"{code}_{name}_{year}_违规处罚_{short}.pdf"
            url = CNINFO_STATIC + str(a["url"]).lstrip("/")
            res = dl.download_pdf(url, dest, min_size=10_000)
            status = res["status"]
            if status == "failed":
                summary["failed"] += 1
            elif status == "downloaded":
                summary["downloaded"] += 1
            else:
                summary["skipped"] += 1
            items.append(
                {
                    "type": "violation_announcement",
                    "code": code,
                    "name": name,
                    "year": int(year) if year.isdigit() else None,
                    "tier": tier,
                    "title": a["title"],
                    "announcement_date": a.get("announcementTime", ""),
                    "announcement_id": a.get("announcementId"),
                    "url": url,
                    "path": str(dest.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                    **res,
                }
            )
            print(f"    {status:16s} {dest.name[:60]} {res['size']/1e3:.0f}KB {res['error']}", flush=True)
            if status == "downloaded":
                time.sleep(1.1 + random.random() * 0.6)
    summary["selected"] = selected_total
    summary["items"] = items
    save_json(META_DIR / "violations_selected.json", summary)
    _write_csv(
        META_DIR / "violations_selected.csv",
        items,
        ["type", "code", "name", "year", "tier", "title", "announcement_date", "announcement_id", "url", "path", "status", "size", "sha256", "error"],
    )
    return summary


# 财务摘要中选用的指标：(选项, 指标, 单位)
FINANCIAL_INDICATORS: list[tuple[str, str, str]] = [
    ("常用指标", "营业总收入", "元"),
    ("常用指标", "营业成本", "元"),
    ("常用指标", "归母净利润", "元"),
    ("常用指标", "净利润", "元"),
    ("常用指标", "扣非净利润", "元"),
    ("常用指标", "股东权益合计(净资产)", "元"),
    ("常用指标", "商誉", "元"),
    ("常用指标", "经营现金流量净额", "元"),
    ("常用指标", "基本每股收益", "元/股"),
    ("常用指标", "每股净资产", "元/股"),
    ("常用指标", "每股现金流", "元/股"),
    ("常用指标", "净资产收益率(ROE)", "%"),
    ("常用指标", "总资产报酬率(ROA)", "%"),
    ("常用指标", "毛利率", "%"),
    ("常用指标", "销售净利率", "%"),
    ("常用指标", "期间费用率", "%"),
    ("常用指标", "资产负债率", "%"),
    ("成长能力", "营业总收入增长率", "%"),
    ("成长能力", "归属母公司净利润增长率", "%"),
    ("财务风险", "流动比率", "倍"),
    ("财务风险", "速动比率", "倍"),
    ("营运能力", "应收账款周转率", "次"),
    ("营运能力", "存货周转率", "次"),
    ("营运能力", "总资产周转率", "次"),
]


def step_financial() -> dict[str, Any]:
    import pandas as pd
    import akshare as ak

    rows: list[dict[str, Any]] = []
    wide_rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    missing: list[dict[str, Any]] = []
    fetched_at = now_iso()
    wanted = {(cat, ind): unit for cat, ind, unit in FINANCIAL_INDICATORS}

    for idx, (code, name) in enumerate(STOCKS, 1):
        try:
            df = ak.stock_financial_abstract(symbol=code)
        except Exception as exc:  # noqa: BLE001
            errors.append({"code": code, "name": name, "error": f"{type(exc).__name__}: {exc}"})
            print(f"  [financial] {code} {name} FAILED: {exc}", flush=True)
            time.sleep(1.0)
            continue

        df = df.copy()
        df["选项"] = df["选项"].astype(str).str.strip()
        df["指标"] = df["指标"].astype(str).str.strip()
        df = df.drop_duplicates(subset=["选项", "指标"], keep="first")

        for year in TARGET_YEARS:
            period = f"{year}1231"
            if period not in df.columns:
                missing.append({"code": code, "year": year, "reason": "period_column_absent"})
                continue
            wide: dict[str, Any] = {"stock_code": code, "company": name, "year": year, "period": period, "source": "akshare.stock_financial_abstract"}
            got = 0
            for _, r in df.iterrows():
                key = (r["选项"], r["指标"])
                if key not in wanted:
                    continue
                raw = r.get(period)
                if pd.isna(raw):
                    continue
                try:
                    val = float(raw)
                except (TypeError, ValueError):
                    continue
                rows.append(
                    {
                        "stock_code": code,
                        "company": name,
                        "year": year,
                        "period": period,
                        "indicator": r["指标"],
                        "category": r["选项"],
                        "value": round(val, 6),
                        "unit": wanted[key],
                        "source": "akshare.stock_financial_abstract",
                        "fetched_at": fetched_at,
                    }
                )
                wide[r["指标"] if r["选项"] == "常用指标" else f"{r['指标']}(成长)"] = round(val, 6)
                got += 1
            if got:
                wide["indicator_count"] = got
                wide_rows.append(wide)
            else:
                missing.append({"code": code, "year": year, "reason": "no_values"})
        print(f"[{idx}/{len(STOCKS)}] financial {code} {name}: rows so far {len(rows)}", flush=True)
        time.sleep(0.6)

    FINANCIAL_DIR.mkdir(parents=True, exist_ok=True)
    long_csv = FINANCIAL_DIR / "financial_indicators.csv"
    with long_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["stock_code", "company", "year", "period", "indicator", "category", "value", "unit", "source", "fetched_at"])
        w.writeheader()
        w.writerows(rows)

    wide_csv = FINANCIAL_DIR / "financial_indicators_wide.csv"
    if wide_rows:
        pd.DataFrame(wide_rows).sort_values(["stock_code", "year"]).to_csv(wide_csv, index=False, encoding="utf-8-sig")

    summary = {
        "fetched_at": fetched_at,
        "long_rows": len(rows),
        "wide_rows": len(wide_rows),
        "errors": errors,
        "missing": missing,
        "outputs": [str(long_csv.relative_to(PROJECT_ROOT)), str(wide_csv.relative_to(PROJECT_ROOT))],
    }
    save_json(META_DIR / "financial_summary.json", summary)
    print(f"financial indicators: {len(rows)} rows -> {long_csv}", flush=True)
    return summary


def _write_csv(path: Path, items: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for it in items:
            w.writerow({k: it.get(k, "") for k in fields})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--steps",
        default="all",
        help="comma separated: meta,annual,violations,financial or all",
    )
    parser.add_argument("--refresh-meta", action="store_true")
    args = parser.parse_args()
    steps = {"meta", "annual", "violations", "financial"} if args.steps == "all" else {s.strip() for s in args.steps.split(",")}
    META_DIR.mkdir(parents=True, exist_ok=True)

    meta = step_meta(refresh=args.refresh_meta) if ({"meta", "annual", "violations"} & steps) else {}
    if "annual" in steps:
        s = step_annual(meta)
        print("annual summary:", {k: s[k] for k in ("downloaded", "skipped", "failed")}, "missing:", len(s["missing"]))
    if "violations" in steps:
        s = step_violations(meta)
        print("violations summary:", {k: s[k] for k in ("downloaded", "skipped", "failed", "selected")})
    if "financial" in steps:
        step_financial()


if __name__ == "__main__":
    main()
