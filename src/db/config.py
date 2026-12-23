"""MySQL 连接配置：与 scripts/load_mysql.py 保持同一套优先级约定。

优先级：显式参数 > 环境变量 > .env > 默认值。
默认指向本地 127.0.0.1:3306 / tsa_agent，Mac 端可通过 .env 走 SSH 隧道
（MYSQL_HOST=127.0.0.1, MYSQL_PORT=13306）直连 Windows 的完整库。
"""
from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


def load_dotenv(path: Path | str = DEFAULT_ENV_FILE) -> dict[str, str]:
    """读取 .env 为键值字典（与 load_mysql.py 的解析规则一致，无第三方依赖）。"""
    p = Path(path)
    values: dict[str, str] = {}
    if not p.exists():
        return values
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


class MySQLConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(3306, ge=1, le=65535)
    user: str = "root"
    password: str = ""
    database: str = "tsa_agent"
    charset: str = "utf8mb4"
    connect_timeout: int = Field(10, ge=1, le=120)
    read_timeout: int | None = None
    autocommit: bool = True

    @classmethod
    def from_env(
        cls,
        env_file: Path | str | None = DEFAULT_ENV_FILE,
        **overrides: object,
    ) -> "MySQLConfig":
        """按 显式参数 > 环境变量 > .env > 默认值 组装配置。

        overrides 中传 None 的项会被忽略，便于 CLI 未指定参数时回退。
        """
        env = {**(load_dotenv(env_file) if env_file else {}), **os.environ}
        data: dict[str, object] = {
            "host": env.get("MYSQL_HOST", "127.0.0.1"),
            "port": int(env.get("MYSQL_PORT", "3306")),
            "user": env.get("MYSQL_USER", "root"),
            "password": env.get("MYSQL_PASSWORD", ""),
            "database": env.get("MYSQL_DB", "tsa_agent"),
        }
        for key, value in overrides.items():
            if value is not None:
                data[key] = int(value) if key == "port" and value is not None else value
        return cls.model_validate(data)

    def masked_dsn(self) -> str:
        """用于日志展示的脱敏连接串，不泄露密码。"""
        return f"mysql://{self.user}:***@{self.host}:{self.port}/{self.database}"

    def pymysql_kwargs(self, *, database: str | None = None) -> dict:
        kwargs = {
            "host": self.host,
            "port": self.port,
            "user": self.user,
            "password": self.password,
            "database": self.database if database is None else database,
            "charset": self.charset,
            "connect_timeout": self.connect_timeout,
            "autocommit": self.autocommit,
        }
        if self.read_timeout is not None:
            kwargs["read_timeout"] = self.read_timeout
        return kwargs
