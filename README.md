# TSA-Agent

Mac 开题文稿与汇报接续说明：[`docs/mac_thesis_handoff.md`](docs/mac_thesis_handoff.md)。当前以用户原版Word为底稿做最小范围修改。

当前重点为毕业设计开题：最新文稿位于 `thesis/01-proposal/开题报告-肖文杰_最小改动稿`（Markdown、Word、PDF），另有黄色标注对照版。仅局部补充时间策略、智能体职责、候选风险及LR/RF下游三组对照，保留原有章节、33条参考文献、路线图和格式；原大纲仅增加一条预测验证子目。正式题目为“面向供应链风险识别的时效感知检索增强多智能体方法”，现有11家企业为开题试点，正式研究将扩展并确定样本。修改说明见 `thesis/01-proposal/最小改动说明_20261226.md`，原路线图见 `thesis/06-figures/fig_06_technical_roadmap_proposal.png`，原书目见 `thesis/08-references/proposal_references_33.bib`。新增实验为拟开展方案；上一轮较大范围修改稿未纳入本次同步，第三方论文全文和编制临时文件仅本地保存。

面向上市公司年报的**时序 / 多智能体 RAG 问答系统**（毕业论文项目），覆盖 11 家公司 2020–2024 年的年报、公告、财务指标与供应链数据。

本仓库采用 **Mac + Windows 双端分工**开发：Mac 负责系统、接口、前端与文档等轻量基础功能；Windows（GPU）负责数据抓取、切块、向量索引与消融实验等算力密集任务。

---

## 目录

- [研究问题与核心机制](#研究问题与核心机制)
- [项目结构](#项目结构)
- [双端分工约定](#双端分工约定)
- [环境搭建](#环境搭建)
- [数据流水线](#数据流水线)
- [查询层与 API](#查询层与-api)
- [配置与消融开关](#配置与消融开关)
- [测试与自检](#测试与自检)
- [数据库部署](#数据库部署)
- [Git 与文档维护约定](#git-与文档维护约定)

---

## 研究问题与核心机制

| 研究问题 | 机制 | 实现位置 |
|---|---|---|
| **RQ1** 如何保留年报的结构与时序信息 | 结构感知切块 + 章节/年份/文档类型元数据 | `src/retrieval/structural_chunk.py`、`src/data/chunker.py` |
| **RQ2** 如何兼顾相关性与时效性 | 相关度 × 时间衰减重排（`temporal_decay_lambda`） | `src/retrieval/temporal_rerank.py`、`src/retrieval/hybrid.py` |
| **RQ3** 如何降低多期年报问答的幻觉与遗漏 | 多专家并行检索（财务/违规/供应链/文本）+ 核验智能体交叉复核与失败回查 | `src/agents/tsa_graph.py`、`src/agents/verifier.py` |

智能体层基于 LangGraph 提供两套状态图：`src/agents/graph.py`（基础骨架）与 `src/agents/tsa_graph.py`（完整 TSA 流程）。所有开关集中在 `configs/experiment.py` 的 `AblationConfig`，图结构会按开关动态跳过对应节点，便于用同一套代码跑 baseline → full 的逐级消融对照。

实测数据规模（见 `docs/data_pipeline.md`）：54 份年报、约 21,086 个 chunk、424 道带证据评测题。

---

## 项目结构

```
TSA-Agent/
├── configs/                  # Pydantic 配置 + YAML 消融开关
│   ├── data.py / data.yaml           # 数据层配置
│   ├── experiment.py / experiment.yaml  # 实验配置、AblationConfig、ablation_chain()
│   └── experiment_siliconflow.yaml   # 硅基流动 LLM 消融配置（密钥走 .env）
├── src/
│   ├── data/                 # 数据模型、PDF 解析、切块、财务/评测集构造
│   ├── retrieval/            # 结构切块、BM25+向量混合检索、时间衰减重排
│   ├── agents/               # LangGraph 状态图、节点、核验智能体
│   ├── db/                   # 【Mac 新增】MySQL 查询封装（MySQLConfig/MySQLClient/TSAQueries）
│   ├── api/                  # 【Mac 新增】FastAPI 只读查询接口
│   └── eval/                 # 评测相关
├── scripts/
│   ├── fetch_data.py                 # 巨潮年报/公告/财务数据抓取
│   ├── parse_supply_chain_reports.py # 年报供应链解析
│   ├── clean_supply_chain.py         # 供应链清洗
│   ├── build_qa_seed.py              # QA 种子集构造
│   ├── load_mysql.py                 # ETL 幂等入库
│   ├── query_mysql.py                # 【Mac 新增】查询 CLI（14 子命令，支持 --dry-run）
│   └── serve_api.py                  # 【Mac 新增】FastAPI 服务启动器
├── experiments/
│   ├── run_ablation.py               # 逐级消融实验
│   ├── smoke_data.py / smoke_graph.py / smoke_tsa_graph.py  # 数据层/图冒烟
│   ├── smoke_db.py                   # 【Mac 新增】查询封装冒烟
│   └── smoke_api.py                  # 【Mac 新增】FastAPI 接口冒烟
├── deploy/
│   ├── mysql/schema.sql              # 8 张业务表 DDL（utf8mb4 + ngram 全文索引）
│   └── docker-compose.yml            # MySQL 8 容器编排
├── docs/
│   ├── setup_mac.md                  # Mac 环境搭建与三种 MySQL 接法
│   └── data_pipeline.md              # 数据流水线说明
├── thesis/                   # 毕业论文独立目录（开题/中期/草稿/定稿/图表/文献/学校模板附表）
├── data/                     # raw / processed / benchmark 数据目录（.gitkeep）
├── requirements.txt          # 完整依赖（Windows GPU / 实验）
├── requirements-lite.txt     # 轻量依赖（Mac / 系统与接口开发）
└── verify_tsa_env.py         # 环境自检（--lite 模式只校验轻量依赖）
```

---

## 双端分工约定

- **Mac（本机）**：系统 / 接口 / 前端 / 文档，使用轻量依赖 `requirements-lite.txt`，不安装 torch / chromadb / transformers 等 ML 包。
- **Windows（GPU）**：数据抓取、PDF 解析、切块、向量索引、消融实验，使用完整 `requirements.txt`。

为跨平台协作已做的适配：

| 机制 | 位置 | 作用 |
|---|---|---|
| 轻量依赖清单 | `requirements-lite.txt` | 剔除 ML / CUDA 包 |
| 延迟导入 | `src/retrieval/hybrid.py`、`src/db/client.py` | 未装 ML 驱动或 pymysql 时导入相关模块不失败 |
| 环境自检 `--lite` | `verify_tsa_env.py` | 只校验轻量依赖，不要求 CUDA |
| 跨平台换行符 | `.gitattributes` | 源码统一 LF，`.bat` 保留 CRLF |
| 字体自动探测 | `experiments/smoke_data.py` | Win 微软雅黑 → Mac PingFang → Linux Noto |
| dry-run 模式 | `src/db/`、`src/api/`、`scripts/query_mysql.py` | 无 MySQL 时预览 SQL / 联调接口 |

> 注意：`HybridRetriever.build()` 会强制导入 `chromadb` 与 `sentence_transformers`，轻量环境不能调用；`configs/experiment.yaml`、`experiment.py`、`hybrid.py` 默认 `device: cuda`，Mac 上实例化检索器需显式传 `cpu` 或 `mps`。

---

## 环境搭建

### Mac 轻量开发环境

```bash
# 使用 conda 创建 Python 3.11 环境（与锁定依赖版本最稳）
conda create -n tsa_agent python=3.11 -y
conda activate tsa_agent

pip install -r requirements-lite.txt
python verify_tsa_env.py --lite        # 全部通过即环境就绪
```

### Windows 完整环境

```bash
pip install -r requirements.txt
python verify_tsa_env.py               # full 模式会校验 CUDA / chromadb
```

### MySQL 连接配置

连接参数优先级：**显式参数 > 环境变量 > `.env` > 默认值**，与 `scripts/load_mysql.py` 完全一致。参考 `.env.example` 创建 `.env`：

```ini
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=...
MYSQL_DB=tsa_agent
# 消融实验使用 SiliconFlow 时填写（兼容 OpenAI 协议，勿提交 .env）
SILICONFLOW_API_KEY=...
```

Mac 端三种接法（Docker 本地库 / Homebrew / SSH 隧道连 Windows 完整库）详见 `docs/setup_mac.md`。走 SSH 隧道时设 `MYSQL_PORT=13306` 即可，无需改代码。

---

## 数据流水线

Windows 端按顺序执行（详见 `docs/data_pipeline.md`）：

```bash
python scripts/fetch_data.py --steps all    # 抓取年报、违规公告、财务指标
python scripts/parse_supply_chain_reports.py  # 年报供应链解析
python scripts/clean_supply_chain.py          # 供应链清洗
python scripts/build_qa_seed.py               # 构造带证据的 QA 评测集
python scripts/load_mysql.py                  # 幂等入库到 8 张表
```

`scripts/load_mysql.py` 支持 `--host/--port/--user/--password/--db`、`--only-chunks-limit N`（冒烟导入）等参数。

---

## 查询层与 API

Mac 端新增的 `src/db/` + `src/api/` 是面向基础功能开发的只读查询基础设施。

### 1. Python 查询封装（`src/db`）

```python
from src.db import TSAQueries

with TSAQueries() as q:
    chunks = q.chunks(company="紫光股份", year=2024, doc_type="annual_report", limit=10)
    fin = q.financial_indicators(stock_code="000938", year=2024)
    qa = q.qa_with_evidence("q001")   # 题目 + 证据 chunk 原文
```

`TSAQueries` 覆盖 `reports / chunks / financial_indicators / supply_chain / announcements / benchmark_qa / experiment_runs` 等 8 张表，含 `search_chunks`（ngram 全文检索）、`chunks_by_ids`、`violation_announcements`、`overview` 等便捷方法。全部 `%s` 参数化传参、过滤字段与表名白名单化，避免 SQL 注入。

### 2. 命令行查询（`scripts/query_mysql.py`）

```bash
python scripts/query_mysql.py overview --json
python scripts/query_mysql.py chunks --company 紫光股份 --year 2024 --limit 5
python scripts/query_mysql.py --dry-run search --keyword 营业收入   # 无库预览 SQL
```

### 3. FastAPI 只读接口（`src/api`）

18 个只读端点，逐一映射 `TSAQueries` 的方法，统一响应信封 `DataResponse`（`data` / `count` / `dry_run` / `sql_preview`），自带 `/docs` Swagger 文档与 `/openapi.json`。

```bash
python scripts/serve_api.py --dry-run          # 无 MySQL，仅预览 SQL，打开 http://127.0.0.1:8000/docs
python scripts/serve_api.py --port 8080        # 按 .env 连接真实 MySQL
# 或
uvicorn src.api.app:app --host 127.0.0.1 --port 8000
```

主要端点：

| 路径 | 说明 |
|---|---|
| `GET /health` | 服务状态、脱敏连接串 |
| `GET /overview` | 8 张表行数统计 |
| `GET /reports`、`GET /reports/{report_id}` | 文档元信息 |
| `GET /chunks`、`GET /chunks/search`、`POST /chunks/by-ids` | 检索片段、全文检索、证据批量取回 |
| `GET /financial-indicators`、`GET /supply-chain` | 财务指标、供应链记录 |
| `GET /announcements`、`GET /announcements/violations` | 公告台账、违规公告 |
| `GET /benchmark-qa`、`GET /benchmark-qa/{qa_id}/evidence`、`.../with-evidence` | 评测集与证据 |
| `GET /experiment-runs`、`GET /meta/*` | 实验记录、公司/年份/表结构 |

`--dry-run` 或环境变量 `TSA_API_DRY_RUN=1` 时仅生成 SQL 预览、不连接数据库，方便 Mac 端无库联调前端。错误统一处理：`ValueError → 400`、`RuntimeError` / `pymysql.MySQLError → 503`，均不泄露凭据。

---

## 配置与消融开关

`configs/experiment.yaml` 定义单次实验配置，`configs/experiment.py` 的 `AblationConfig` 集中管理模块开关。`ablation_chain()` 预置论文逐级叠加链条：

```
naive_rag → plus_metadata → plus_struct_chunk → plus_hybrid
          → plus_temporal_rerank → full_tsa_agent
另有 single_agent 单智能体对照基线
```

运行消融实验（Windows 端，需准备好 `data/benchmark/qa.jsonl` 与 `data/processed/chunks.jsonl`）：

```bash
# 默认离线 mock 模式
python experiments/run_ablation.py --out outputs/ablation

# 接入硅基流动真实 LLM + 本地 bge 稠密检索 / 交叉重排（GPU）
python experiments/run_ablation.py \
    --config configs/experiment_siliconflow.yaml \
    --out outputs/ablation_sf \
    --embedding-model BAAI/bge-small-zh-v1.5 \
    --reranker BAAI/bge-reranker-large \
    --device cuda
```

`--config` 中 `model.provider: openai` + `base_url: https://api.siliconflow.cn/v1` 即可复用 `_llm()` 调用 SiliconFlow 的 OpenAI 兼容端点；密钥从 `.env` 的 `SILICONFLOW_API_KEY` 读取（run_ablation.py 会自动加载 `.env`，不覆盖已有环境变量）。账号可用模型可通过 `GET https://api.siliconflow.cn/v1/models` 查询，`configs/experiment_siliconflow.yaml` 默认使用非思考型 `Qwen/Qwen3-30B-A3B-Instruct-2507`；也可替换为 `deepseek-ai/DeepSeek-V3.2`、`deepseek-ai/DeepSeek-V4.1-Flash` 等。

补充参数：`--limit N` 按 (年份, 题型) 分层抽样 N 题做快速验证；`--dense-embeddings PATH` 指定 chunk 嵌入缓存（默认 `outputs/cache/chunks_<模型名>.npy`，首次自动生成）；`--reranker` 启用本地 cross-encoder 重排；`--save-db` 将汇总写入 MySQL `experiment_runs` 表供 Mac 端 `/experiment-runs` 读取。准确率为剔除 `【来源】` 引用块后的数值代理命中率，汇总写入 `summary.json`，逐题明细写入 `metrics.jsonl`。

---

## 测试与自检

无需真实 MySQL 即可运行全部冒烟测试：

```bash
python verify_tsa_env.py --lite     # 轻量环境依赖自检
python experiments/smoke_data.py    # 数据层
python experiments/smoke_graph.py   # 基础图
python experiments/smoke_tsa_graph.py  # 完整 TSA 图
python experiments/smoke_db.py      # 查询封装（dry_run 校验 26 条 SQL + 注入防护）
python experiments/smoke_api.py     # FastAPI 接口（20 个端点用例）
```

---

## 数据库部署

MySQL 8 表结构见 `deploy/mysql/schema.sql`（8 张业务表，utf8mb4，chunk 全文使用 ngram 分词）。可用 Docker Compose 快速起本地库（在项目根目录执行，首次启动空数据卷会自动执行 `schema.sql` 建库建表）：

```bash
docker compose -f deploy/docker-compose.yml --env-file .env up -d
docker compose -f deploy/docker-compose.yml ps          # 查看状态
docker compose -f deploy/docker-compose.yml down        # 停止（保留数据卷）
docker compose -f deploy/docker-compose.yml down -v     # 停止并清空数据
```

`MYSQL_ROOT_PASSWORD` 复用 `.env` 中的 `MYSQL_PASSWORD`（无 `.env` 时回退 `tsa_root_pw`），端口默认 `3306`；也支持直接 `mysql -uroot -p < deploy/mysql/schema.sql` 手动建表。

---

## Git 与文档维护约定

- 主分支为 `main`；Mac 端 `origin` 使用 SSH（`git@github.com:xxiao-qqqi/TSA-Agent.git`，经 `ssh.github.com:443` 绕过受限端口）。
- `.gitattributes` 统一源码为 LF，`.bat` 保留 CRLF，避免跨系统整文件 diff。
- **文档随代码同步更新**：每次推送代码前/时，须同步更新本 README（及受影响的 `docs/` 文档），使项目结构、用法、命令与最新代码保持一致；不要提交 `.env`、密钥或大体积数据文件。
- **推送由用户触发**：代码更新完成后，由用户明确要求推送时，再同步更新说明文档并一并提交推送。
