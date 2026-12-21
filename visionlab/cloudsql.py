"""Cloud SQL for MySQL. No cloud dependency or authentication in local mode."""

import os
import re
from dataclasses import dataclass

from sqlalchemy import create_engine, event

SERVICE = "VisionLab · Cloud SQL"


@dataclass(frozen=True)
class Config:
    instance: str
    database: str = "visionlab"
    user: str = "visionlab_app"
    ip_type: str = "PUBLIC"

    def __post_init__(self):
        if not re.fullmatch(r"[a-z0-9-]+:[a-z0-9-]+:[a-z0-9-]+", self.instance):
            raise ValueError("Cloud SQL 实例连接名应为 project:region:instance")
        if self.ip_type not in ("PUBLIC", "PRIVATE"):
            raise ValueError("VL_CLOUD_SQL_IP_TYPE 必须是 PUBLIC 或 PRIVATE")
        if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", self.database):
            raise ValueError("请检查 Cloud SQL 数据库名")
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", self.user)
            or self.user.lower() == "root"
        ):
            raise ValueError("工作台需要专用的数据库账号，请勿使用 root")

    @classmethod
    def load(cls):
        return cls(
            os.environ.get("VL_CLOUD_SQL_INSTANCE", "").strip(),
            os.environ.get("VL_CLOUD_SQL_DB", cls.database),
            os.environ.get("VL_CLOUD_SQL_USER", cls.user),
            os.environ.get("VL_CLOUD_SQL_IP_TYPE", cls.ip_type).upper(),
        )

    @property
    def account(self):
        return f"{self.instance}/{self.database}/{self.user}"

    def password(self):
        password = os.environ.get("VL_CLOUD_SQL_PASSWORD")
        if not password:
            from .credentials import Secrets

            vault = Secrets()
            if vault.backend is not None:
                password = vault.backend.get_password(SERVICE, self.account)
        if not password:
            raise RuntimeError(
                "未找到数据库凭据，请先运行 Cloud SQL 初始化或设置 VL_CLOUD_SQL_PASSWORD"
            )
        return password


def open_connector(config):
    try:
        from google.cloud.sql.connector import Connector, IPTypes
    except ImportError:
        raise RuntimeError(
            "缺少 Google Cloud SQL 连接器，请安装 requirements-cloudsql.txt"
        ) from None
    return Connector(ip_type=IPTypes[config.ip_type], refresh_strategy="LAZY")


def cloud_engine(config):
    password = config.password()
    connector = open_connector(config)

    def dial():
        return connector.connect(
            config.instance,
            "pymysql",
            user=config.user,
            password=password,
            db=config.database,
            charset="utf8mb4",
            connect_timeout=15,
            read_timeout=60,
            write_timeout=60,
        )

    try:
        engine = create_engine(
            "mysql+pymysql://",
            creator=dial,
            pool_size=3,
            max_overflow=2,
            pool_pre_ping=True,
            pool_recycle=1500,
            hide_parameters=True,
        )
    except Exception:
        connector.close()
        raise
    engine.update_execution_options(visionlab_cloud=True)
    event.listen(engine, "engine_disposed", lambda _: connector.close(), once=True)
    return engine
