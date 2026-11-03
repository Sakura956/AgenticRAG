"""数据库连接与会话管理。

统一暴露 engine / SessionLocal / Base，供 repo 各模块复用。
严格分层：只有 repo/ 层允许 import sqlalchemy。
"""
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config.settings import get_settings

# 全局配置单例
settings = get_settings()

# 异步引擎：aiomysql 驱动；pool_pre_ping=True 在连接被断开时自动重连
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
)

# 会话工厂：expire_on_commit=False 保证提交后对象属性仍可读
# autoflush=False 由业务层显式控制 flush 时机，避免副作用
SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类，Alembic 用 Base.metadata 生成迁移。"""


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖：为每个请求提供一个数据库会话，请求结束自动关闭。"""
    async with SessionLocal() as session:
        yield session