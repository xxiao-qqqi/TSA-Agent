# macOS 开发环境配置（轻量系统开发机）

本文档对应"Mac 写代码与系统、Windows 跑数据与实验"的分工方案。Mac 端只需要轻量 Python 环境与一个可用的 MySQL，**不安装 torch / transformers / chromadb，也不放 `data/raw` 的 369 MB 年报原件**；需要完整数据或重计算时，回连 Windows 机器。

## 1. 分工约定

| | Mac（本机） | Windows（实验机） |
|---|---|---|
| 定位 | 系统/接口/前端开发、文档、小脚本 | 数据抓取、切块、向量索引、消融实验 |
| Python | `requirements-lite.txt`（无 ML 依赖） | `requirements.txt` + CUDA torch |
| MySQL | 本地容器（空库或小样本）或 SSH 隧道连 Windows | 本地 `tsa_agent` 库（完整数据） |
| 数据 | 不放 `data/raw`；`data/processed` 可选 | 完整 54 份年报 + 56 份公告 + 21,086 chunk |
| 变更流 | 改代码 → `git push` | `git pull` → 跑数据/实验 → 提交结果与文档 |

## 2. 拉代码与 Git 换行符

```bash
git clone https://github.com/xxiao-qqqi/TSA-Agent.git
cd TSA-Agent
git config --global core.autocrlf input   # 建议：提交时把 CRLF 转成 LF
```

仓库已加入 `.gitattributes`（`* text=auto eol=lf`，`*.bat` 保留 CRLF），确保 Windows 与 macOS 来回提交不会出现整文件换行符 diff。

## 3. 轻量 Python 环境

```bash
brew install python@3.11
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements-lite.txt
python verify_tsa_env.py --lite
```

- `requirements-lite.txt` 包含数据解析、LangGraph、FastAPI/Streamlit、MySQL 驱动等非 ML 依赖。
- `src/retrieval/hybrid.py` 对 `sentence_transformers`、`chromadb` 采用延迟导入，未安装时导入 `src.agents`、`src.data` 不会失败；向量检索会退化为词法通道（`rank-bm25`）。
- 如果之后确实要在 Mac 上跑完整检索/评测，再安装 arm64 版 `torch`（CPU/MPS 即可，不需要 CUDA）与 `sentence-transformers`、`chromadb`，版本见 `requirements.txt`。
- 不需要 `activate_tsa_agent.bat`；`PYTHONIOENCODING=utf-8` 在 macOS 上也无需设置。

## 4. MySQL 三种获取方式

先准备 `.env`（已被 `.gitignore` 忽略，切勿提交）：

```bash
cp .env.example .env
# 按下面所选方式填写 MYSQL_HOST / MYSQL_PORT / MYSQL_USER / MYSQL_PASSWORD / MYSQL_DB
```

### 方式 A：Docker Compose（推荐，跨平台一致）

```bash
docker compose -f deploy/docker-compose.yml --env-file .env up -d
docker compose -f deploy/docker-compose.yml ps
```

- `MYSQL_ROOT_PASSWORD` 直接复用 `.env` 的 `MYSQL_PASSWORD`，保证与 `scripts/load_mysql.py` 一致；未配置时回退 `tsa_root_pw`。
- 首次启动（空数据卷）会自动执行 `deploy/mysql/schema.sql` 建库建表；之后不会重复执行，重建用 `down -v`。
- Apple Silicon 会自动拉 arm64 镜像，**不要**手加 `--platform linux/amd64`（走模拟会慢很多）。

### 方式 B：Homebrew 本地 MySQL

```bash
brew install mysql@8.0
brew services start mysql@8.0
mysql -uroot < deploy/mysql/schema.sql
```

### 方式 C：SSH 隧道连 Windows 的完整库（推荐临时查数据时用）

不修改 Windows MySQL 的 `bind-address`，通过 SSH 端口转发访问（Windows 需开启 OpenSSH Server）：

```bash
ssh -N -L 13306:127.0.0.1:3306 你的用户名@Windows的Tailscale或局域网IP
```

Mac 的 `.env` 写 `MYSQL_HOST=127.0.0.1`、`MYSQL_PORT=13306`、`MYSQL_USER=root`、`MYSQL_PASSWORD=<Windows MySQL密码>`，即可用 `python scripts/load_mysql.py --steps schema` 或在 FastAPI/Streamlit 中直连完整数据。

## 5. 数据策略

- **默认**：Mac 不拷贝 `data/raw`（329 MB）和 `data/processed`（39 MB）。只建空表即可开发接口与页面；需要样本数据时只导小表：
  ```bash
  python scripts/load_mysql.py --steps supply_chain,financial
  ```
  （两者合计不到 1 MB，不依赖 chunk。）
- **需要完整数据**：走方式 C 隧道；或从 Windows 导出 `python -m mysqldump` 的 `dump.sql`（压缩后几十 MB）导入；或临时拷 `data/processed/chunks.jsonl`（39 MB）与 `data/benchmark/qa_seed.jsonl`（236 KB）。
- **不要跨机器复制 `chroma_db/`**（向量索引依赖库版本，且通常未入库），需要时在 Windows 重建。

## 6. macOS 与 Windows 的差异点

| 项 | 说明 |
|---|---|
| `activate_tsa_agent.bat` | Windows 专用，Mac 忽略 |
| 字体 | `experiments/smoke_data.py` 已改为自动探测：Windows `msyh.ttc` → macOS `PingFang.ttc` / `STHeiti` / `Hiragino Sans GB` → Linux Noto / wqy |
| 换行符 | `.gitattributes` 统一 LF；批处理保留 CRLF |
| 终端编码 | macOS 默认 UTF-8，无需 `PYTHONIOENCODING` |
| 依赖接口 | 巨潮/akshare 抓取在 Mac 可运行，但不装 `akshare`/`tushare` 时 `fetch_data.py` 的财务步骤会跳过；抓取仍建议在 Windows 上做 |
| 重型依赖 | torch、chromadb、ragas、crewai、akshare 不在 `requirements-lite.txt` 内 |

## 7. 日常协作流程

```bash
# Mac：新建分支开发
git checkout -b feat/xxx
git add <files> && git commit -m "..." && git push -u origin feat/xxx

# Windows：拉取并在完整环境验证/出实验
git pull origin feat/xxx
python scripts/load_mysql.py --steps reports   # 涉及数据时才执行
python experiments/run_ablation.py ...         # 重任务在此
```

需要直接在 Mac 上调用 Windows 完整环境时，可用 VS Code Remote-SSH（配合 Tailscale 组网）或 `ssh` 登录后执行命令，数据和 GPU 都留在 Windows。

## 8. 常见问题

| 现象 | 处理 |
|---|---|
| `ModuleNotFoundError: sentence_transformers` / `chromadb` | 正常：Mac 轻量环境没有 ML 依赖，向量检索会退化为词法通道；需要完整检索请到 Windows 跑，或自行安装 arm64 torch |
| `verify_tsa_env.py` 报 torch MISSING | 用 `--lite` 模式检查；Mac 不要求 torch |
| `Access denied for user 'root'` | Python 连 3306 被拒：检查 `.env` 密码与容器/本地 MySQL 一致；`load_mysql.py` 优先级为 命令行 > 环境变量 > `.env` > 默认值 |
| Compose 启动后表不存在 | 初始化脚本只在空数据卷首次启动执行；`down -v` 后重启，或手动 `mysql < deploy/mysql/schema.sql` |
| 隧道连接超时 | 确认 Windows 已安装并启动 OpenSSH Server、防火墙放行 22、本地转发端口 13306 未被占用 |
| `psycopg`/SSL 类错误 | Homebrew MySQL 8 默认认证插件 `caching_sha2_password`，`pymysql` 需 `cryptography`：`pip install cryptography` |
