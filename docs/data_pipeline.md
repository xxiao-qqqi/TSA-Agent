# 数据采集与 MySQL 入库指南

本文档说明 TSA-Agent 数据层的采集、清洗、切块与入库流程，以及 11 家公司 2020–2024 年的实测结果与已知口径。适用对象：需要复现数据、扩展公司样本或对接 MySQL 的开发者。

> 原始数据产物（PDF、JSONL、CSV、图表）体积较大，按 `.gitignore` 不入库；本文档与 `scripts/`、`deploy/mysql/schema.sql` 均可直接执行复现。

## 1. 数据概览（2020–2024，11 家公司）

| 数据类型 | 来源 | 数量 | 落库表 |
|---|---|---|---|
| 年度报告 PDF | 巨潮资讯网 | 54 份 / 283.9 MB / 12,240 页 | `reports`、`chunks` |
| 违规、问询、诉讼公告 PDF | 巨潮资讯网（标题关键词筛选） | 56 个文件（台账 61 条） | `reports`、`chunks`、`announcements` |
| 检索 chunk | 现有 `ingest()` 切块（800 字 / 120 重叠） | 21,086 条 | `chunks` |
| 结构化财务指标 | akshare `stock_financial_abstract` | 1,298 行（55 个公司-年 × 约 24 指标） | `financial_indicators` |
| 供应链交易记录 | CSMAR 原表清洗 + 年报前五名解析 | 635 条（CSMAR 50 + 年报 585） | `supply_chain_records` |
| 评测 QA 种子集 | 自动构造，带证据 chunk | 424 题（证据 510 条，孤立证据 0） | `benchmark_qa`、`qa_evidence` |

样本公司：000533 顺钠股份、000679 大连友谊、000938 紫光股份、002296 辉煌科技、002307 北新路桥、002657 中科金财、002721 金一文化、300058 蓝色光标、300231 银信科技、601231 环旭电子、688425 铁建重工。

- 年报计划 55 份（11 × 5），实际 54 份；唯一缺口为铁建重工 2020 年报（2021-06 才上市，属预期缺失）。
- 供应链接续覆盖 54/54 个公司-年，财务指标 55/55 个公司-年。
- 002296、688425、601231（仅 1 条）无有效违规/问询公告，RQ3 多专家实验时这三家仅有年报与财务证据。

## 2. 新增文件

| 文件 | 作用 |
|---|---|
| `scripts/fetch_data.py` | 巨潮公告目录 / 年报 / 违规公告下载（限速、重试、断点续传）+ akshare 财务指标抓取 |
| `scripts/parse_supply_chain_reports.py` | 从年报 PDF「主要销售客户 / 主要供应商」章节抽取前五名明细与合计 |
| `scripts/clean_supply_chain.py` | 清洗 CSMAR 供应链原表（去重、代码标准化、行业统一、关联交易标记），并合并年报解析结果 |
| `scripts/build_qa_seed.py` | 基于入库 chunk 构造带证据 `chunk_id` 的评测 QA 种子集 |
| `scripts/load_mysql.py` | 建表并导入公告、供应链、财务指标、报告/切块、QA 到 MySQL |
| `deploy/mysql/schema.sql` | MySQL 8 建表 DDL（8 张表） |
| `deploy/docker-compose.yml` | 一键起本地 MySQL 8（挂载 schema.sql 初始化，Mac / Windows 通用） |
| `.env.example` | 数据库连接变量模板，复制为 `.env` 使用（`.env` 已被忽略） |
| `requirements-lite.txt` | 轻量开发依赖（不含 torch / chromadb 等 ML 组件，适合 macOS 做系统开发） |
| `docs/setup_mac.md` | macOS 开发环境配置：轻量环境、Docker/Homebrew/SSH 隧道三种 MySQL 接法、跨平台差异 |

## 3. 前置条件

- Python 3.10+，依赖见 `requirements.txt`（新增 `pymysql`；akshare、requests、openpyxl 用于抓取与解析）。
- MySQL 8.0 可访问（默认 `127.0.0.1:3306`，库名 `tsa_agent`，字符集 `utf8mb4`）。
- 网络可访问巨潮资讯网与东方财富接口（抓取环节需要；只跑清洗/入库不需要）。
- 连接配置：复制 `.env.example` 为 `.env` 并填写 `MYSQL_HOST/PORT/USER/PASSWORD/DB`；`load_mysql.py` 也支持命令行参数 `--host --port --user --password --db` 覆盖。

## 4. 复现步骤

```bash
# 1) 抓取公告目录、年报 PDF、违规公告 PDF、财务指标（可断点续传，重复执行自动跳过已下载）
python scripts/fetch_data.py --steps all
# 也可分步：--steps meta | annual | violations | financial；--refresh-meta 强制刷新公告目录

# 2) 年报供应链解析（输出 data/raw/supply_chain/annual_report_supply_chain_auto.csv）
python scripts/parse_supply_chain_reports.py
# 可选：--limit N 只处理前 N 份年报用于抽样验证

# 3) 清洗 CSMAR 原表并合并年报补充
python scripts/clean_supply_chain.py

# 4) 全量切块（生成 data/processed/chunks.jsonl 与 manifest.json）
python -c "from src.data.ingest import ingest; print(ingest())"

# 5) 生成 QA 种子集（data/benchmark/qa_seed.jsonl）
python scripts/build_qa_seed.py

# 6) 建库建表并导入 MySQL
python scripts/load_mysql.py
# 可选：--steps schema,announcements,supply_chain,financial,reports,qa 分步导入
#      --only-chunks-limit 200 仅导入前 200 个 chunk 冒烟
```

- 抓取环节对巨潮做了串行限速、失败重试与本地缓存（`data/raw/_meta/`），中断后重跑即可补齐。
- 各步输出：`data/raw/_meta/annual_reports_selected.csv`、`violations_selected.csv`、`download_log.json`；`data/processed/supply_chain/*.csv`；`data/processed/manifest.json`。

## 5. MySQL 表结构

| 表 | 用途 | 关键字段 |
|---|---|---|
| `reports` | 文档元信息 | `report_id`(sha256 前 12 位)、`doc_type`、`stock_code`、`company`、`year`、`source_file`、`page_count` |
| `chunks` | 切块全文与溯源 | `chunk_id`、`report_id`、`chunk_index`、`page`、`section`、`text`（含 ngram 全文索引） |
| `financial_indicators` | 结构化财务指标长表 | `stock_code`、`year`、`indicator`、`value`、`unit`、`source` |
| `supply_chain_records` | 供应链交易记录 | `stock_code`、`year`、`side`(supplier/customer)、`counterparty`、`amount_wan`、`ratio`、`is_related_party`、`source_type`、`page` |
| `announcements` | 公告台账 | `announcement_id`、`stock_code`、`title`、`announcement_time`、`url`、`tier` |
| `benchmark_qa` | 评测题 | `question_id`、`question`、`answer`、`question_type`、`metadata` |
| `qa_evidence` | 题-证据映射 | `question_id`、`chunk_id` |
| `experiment_runs` | 消融实验指标留档 | `run_id`、`config`、`metrics` |

字段类型与索引以 `deploy/mysql/schema.sql` 为准；全量重建只需重跑 `load_mysql.py`（脚本内为幂等写入）。

## 6. 口径与质量校验

1. **文件名规范**：`{code}_{简称}_{year}年报.pdf`、`{code}_{简称}_{year}_违规处罚_{摘要}.pdf`。`year` 填报告期年份而非披露年份（2024 年年报 2025 年披露，标 2024），否则时效重排会错位。
2. **年报选择**：标题可能含公司全称前缀，选择规则为按结尾匹配 `{year}年年度报告`，并排除摘要、英文版、取消、更正类；`parse_filename_meta` 优先取 `_` 第二段作公司简称。
3. **供应链原表**：42 行 → 去重 7 行、剔除 2 行占比冲突（另存 `supply_chain_conflicts.csv`）→ 33 行干净明细；统一代码分隔符、区分 A 股 6 位与港股 5 位代码；旧行业分类 G8705→I65、K99→L72；标记 `is_related_party` 与对手方为自身的 `is_internal_related`。
4. **年报供应链补充**：识别元/万元/亿元单位与匿名名称（客户1、供应商A），标注「年报未披露具体名称」；每份年报 5 条明细之和与披露合计已抽查一致；`source_type='annual_report_auto'`。
5. **财务口径差异**：akshare「营业总收入」与年报「营业收入」在个别公司不同（紫光股份 2020、中科金财 2024）。QA 生成时要求答案数值能在年报 chunk 原文命中，未命中的题自动剔除；`financial_indicators.source` 记录来源。
6. **QA 证据**：424 题的 `evidence_chunk_ids` 全部能在 `chunks` 中找到；数值题金额可在证据原文命中（元/万元自动换算比对），对比题两年占比均在各自证据中；违规事实题已剔除标题含「不存在」的核查说明类误召回。

## 7. 已知局限

- 违规公告按标题关键词召回，个别为「问询函回复 / 核查意见」而非处罚决定本身；严格处罚清单建议结合证监会/交易所公示页或人工复核 `announcements.tier`。
- 前五大客户/供应商多数公司匿名披露，名称维度仅覆盖少数公司；定量分析请使用合计口径（避免与明细行一起求和）。
- 5 条违规公告因摘要截断后文件名相同而复用同一文件（台账仍为 61 条），如需一一对应可在 `shorten_title()` 中加入 `announcement_id` 后缀。
- 抓取依赖巨潮与 akshare 接口，接口变更或限流可能导致部分失败，重跑 `fetch_data.py` 可补齐；`static.cninfo.com.cn` 必须使用 HTTPS（HTTP 返回 403）。
- 后续做 Hadoop/Spark 批处理时，可将 `data/raw` 作为数据湖输入、`chunks` / `financial_indicators` 作为 MySQL 落地层，并补充增量入库水位表。
