from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import pymysql
from dotenv import load_dotenv


# 从当前文件向上两级定位项目根目录，确保从任意工作目录启动都能找到 .env。
PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class MySQLConfig:
    """创建 MySQL 连接所需的结构化配置。"""

    host: str
    port: int
    user: str
    password: str
    database: str
    charset: str = "utf8mb4"

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "MySQLConfig":
        """从环境变量和项目 .env 文件创建数据库配置。"""

        # 默认读取项目根目录 .env；操作系统已有变量优先，不被文件内容覆盖。
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)

        # 业务配置必须有实际值；密码只要求变量存在，允许本地空密码。
        required_non_empty = ("MYSQL_HOST", "MYSQL_USER", "MYSQL_DATABASE")
        missing_keys = [key for key in required_non_empty if not os.getenv(key)]
        if "MYSQL_PASSWORD" not in os.environ:
            missing_keys.append("MYSQL_PASSWORD")

        if missing_keys:
            missing_text = ", ".join(missing_keys)
            raise RuntimeError(f"缺少数据库环境变量: {missing_text}")

        # 端口必须是整数；使用明确错误信息帮助定位 .env 配置问题。
        port_text = os.getenv("MYSQL_PORT", "3306")
        try:
            port = int(port_text)
        except ValueError as exc:
            raise RuntimeError("MYSQL_PORT 必须是整数") from exc

        return cls(
            host=os.environ["MYSQL_HOST"],
            port=port,
            user=os.environ["MYSQL_USER"],
            password=os.environ["MYSQL_PASSWORD"],
            database=os.environ["MYSQL_DATABASE"],
            charset=os.getenv("MYSQL_CHARSET", "utf8mb4"),
        )


def create_mysql_connection(
    config: MySQLConfig | None = None,
) -> pymysql.connections.Connection:
    """根据显式配置或项目环境变量创建 MySQL 连接。"""

    # 测试或特殊调用可以显式传入配置，正常运行则自动读取项目 .env。
    connection_config = config or MySQLConfig.from_env()

    # DictCursor 让后续菜单查询直接得到“字段名 → 字段值”的字典。
    return pymysql.connect(
        host=connection_config.host,
        port=connection_config.port,
        user=connection_config.user,
        password=connection_config.password,
        database=connection_config.database,
        charset=connection_config.charset,
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
        connect_timeout=5,
    )
