"""One-time database setup and explicit, non-destructive SQLite import."""

from contextlib import closing
from getpass import getpass
from pathlib import Path
import argparse
import os
import secrets
import sqlite3

from sqlalchemy import create_engine, inspect, select

from . import research  # Register the workbench tables as well as task tables.
from .cloudsql import Config, SERVICE, open_connector
from .credentials import Secrets
from .store import connect, meta


def provision(config, vault, admin_password):
    """Only create new, database-scoped users. Never reset an existing password."""
    if (config.database, config.user) != ("visionlab", "visionlab_app"):
        raise ValueError("自定义数据库请自行配置专用账号")
    with closing(open_connector(config)) as connector:
        with closing(
            connector.connect(
                config.instance,
                "pymysql",
                user="root",
                password=admin_password,
                charset="utf8mb4",
                connect_timeout=15,
            )
        ) as conn, conn.cursor() as cur:
            cur.execute("SELECT @@GLOBAL.partial_revokes")
            literal_grants = bool(cur.fetchone()[0])
            for db, user in (
                ("visionlab", "visionlab_app"),
                ("visionlab_test", "visionlab_ci"),
            ):
                account = Config(config.instance, db, user, config.ip_type).account
                cur.execute("SELECT 1 FROM mysql.user WHERE User=%s", (user,))
                exists = cur.fetchone()
                password = vault.get_password(SERVICE, account)
                if exists and not password:
                    raise RuntimeError(
                        f"{user} 已存在且本机无凭据，已停止，未改写账号。"
                    )
                if not exists:
                    password = secrets.token_urlsafe(32) + "!aA1"
                    # Save the random password before issuing nontransactional DDL.
                    vault.set_password(SERVICE, account, password)
                    cur.execute(
                        "CREATE USER %s@'%%' IDENTIFIED BY %s", (user, password)
                    )
                cur.execute(
                    f"CREATE DATABASE IF NOT EXISTS `{db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin"
                )
                # MySQL treats '_' as a wildcard in database-level GRANTs.
                scope = db if literal_grants else db.replace("_", r"\_")
                cur.execute(
                    f"GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX ON `{scope}`.* TO %s@'%%'",
                    (user,),
                )


def copy_snapshot(path, target):
    """Read a single SQLite snapshot; refuse divergent IDs, never overwrite."""
    uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
    src = create_engine("sqlite://", creator=lambda: sqlite3.connect(uri, uri=True))
    counts = {}
    try:
        with src.connect() as source, target.begin() as dest:
            source.exec_driver_sql("BEGIN")
            names = set(inspect(source).get_table_names())
            if "samples" not in names:
                raise ValueError("不是 VisionLab 主库")
            for table in meta.sorted_tables:
                if table.name not in names:
                    continue
                count = 0
                for chunk in source.execute(select(table)).mappings().partitions(100):
                    rows = {r["id"]: dict(r) for r in chunk}
                    query = select(table).where(table.c.id.in_(list(rows)))
                    saved = {r["id"]: dict(r) for r in dest.execute(query).mappings()}
                    new = [r for k, r in rows.items() if k not in saved]
                    if new:
                        dest.execute(table.insert(), new)
                        count += len(new)
                        saved = {
                            r["id"]: dict(r) for r in dest.execute(query).mappings()
                        }
                    if rows != saved:
                        raise ValueError(
                            f"{table.name} 中有冲突或写入差异，已回滚本次导入"
                        )
                counts[table.name] = count
        return counts
    finally:
        src.dispose()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["ensure", "setup", "check", "import"])
    parser.add_argument("--source", type=Path, default=Path("visionlab.sqlite3"))
    args = parser.parse_args()
    config = Config.load()
    if os.environ.get("VL_DATABASE_URL"):
        raise ValueError("请先移除 VL_DATABASE_URL，避免误连")
    if args.action == "ensure" and not os.environ.get("VL_CLOUD_SQL_PASSWORD"):
        vault = Secrets().backend
        if vault is None:
            raise RuntimeError("无法使用本机钥匙串，请检查登录状态")
        accounts = [config.account]
        if (config.database, config.user) == ("visionlab", "visionlab_app"):
            accounts.append(
                Config(config.instance, "visionlab_test", "visionlab_ci").account
            )
        if not all(vault.get_password(SERVICE, account) for account in accounts):
            args.action = "setup"
    if args.action == "setup":
        vault = Secrets().backend
        if vault is None:
            raise RuntimeError("初始化需要 macOS 登录钥匙串")
        provision(
            config, vault, getpass("Cloud SQL root 密码（仅本次初始化，不保存）：")
        )
    engine = connect()
    try:
        with engine.connect() as db:
            name, version = db.exec_driver_sql("SELECT DATABASE(), VERSION()").one()
            if name != config.database or db.dialect.name != "mysql":
                raise RuntimeError("目标数据库不匹配")
            print(f"已连接 {config.instance} / {name} · MySQL {version}")
        if args.action == "import":
            print("新增记录", copy_snapshot(args.source, engine))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
