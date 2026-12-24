"""启动 TSA-Agent FastAPI 查询服务。

用法：
    python scripts/serve_api.py                 # 按 .env / 环境变量连 MySQL
    python scripts/serve_api.py --dry-run       # 无 MySQL，仅预览 SQL
    python scripts/serve_api.py --port 8080 --host 0.0.0.0

连接参数沿用 src.db.config.MySQLConfig（显式 > 环境变量 > .env > 默认），
支持 MYSQL_HOST / MYSQL_PORT / MYSQL_USER / MYSQL_PASSWORD / MYSQL_DB。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# 直接运行本脚本时 sys.path[0] 指向 scripts/，补上项目根以便导入 src
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="TSA-Agent 只读查询 API")
    parser.add_argument("--host", default=os.getenv("TSA_API_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("TSA_API_PORT", "8000")))
    parser.add_argument("--reload", action="store_true", help="开发模式热重载")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅生成 SQL 预览，不连接 MySQL（Mac 端无库调试用）",
    )
    args = parser.parse_args()

    # 通过 app.state 传递 dry_run；--reload 时 uvicorn 会重新导入模块，故同时写环境变量
    if args.dry_run:
        os.environ["TSA_API_DRY_RUN"] = "1"

    uvicorn.run(
        "src.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
