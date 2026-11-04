"""Alembic 迁移环境。

使用异步引擎跑迁移（async 引擎用 run_sync 包裹）；模型统一定义在 repo/ 层，
这里指向同一个 Base.metadata，保证 autogenerate 能直接从 ORM diff 生成增量迁移。
"""
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.config.settings import get_settings
from app.repo.db.database import Base

# 导入 models 以确保所有表被注册进 Base.metadata（autogenerate 依赖它）
import app.repo.db.models  # noqa: F401

# 读取 alembic.ini 中配置的日志
config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 数据库连接串统一从应用配置读取，避免在 ini / 代码里重复硬编码
config.set_main_option("sqlalchemy.url", get_settings().DATABASE_URL)

# autogenerate 的比对目标元数据
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL 而不连接数据库。"""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """在给定的（同步）连接上执行迁移。"""
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """在线模式：用异步引擎建立连接，再通过 run_sync 落到同步连接。"""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """在线模式入口。"""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()