"""任务队列访问层：封装 ARQ 连接池，供 service 层投递后台任务。

ARQ 以 Redis 为后端，属于基础设施访问，故放在 repo/ 层（与数据库 / 向量库同级的
「数据 / 基础设施访问」）。业务层只调用 enqueue_index_document，不感知连接细节。
"""
from arq.connections import ArqRedis, RedisSettings, create_pool

from app.config.settings import get_settings

# 模块级惰性连接池（请求内复用，避免每个请求重新握手 Redis）
_pool: ArqRedis | None = None


async def get_arq_pool() -> ArqRedis:
    """返回 ARQ 连接池单例。"""
    global _pool
    if _pool is None:
        _pool = await create_pool(RedisSettings.from_dsn(get_settings().REDIS_URL))
    return _pool


async def enqueue_index_document(document_id: int) -> None:
    """投递「文档入库」后台任务（任务函数在 worker 进程执行）。"""
    pool = await get_arq_pool()
    await pool.enqueue_job("index_document", document_id)


async def enqueue_cleanup_document(document_id: int) -> None:
    """投递「删除文档向量与切片」后台任务（阶段 6）。"""
    pool = await get_arq_pool()
    await pool.enqueue_job("cleanup_document", document_id)


async def enqueue_rebuild_embeddings(
    user_id: int | None = None, org_id: int | None = None
) -> None:
    """投递「按新 embedding 配置重建指定范围全部向量」后台任务。

    user_id / org_id 二选一：提供 org_id 表示组织范围，否则为个人范围。
    """
    pool = await get_arq_pool()
    await pool.enqueue_job("rebuild_embeddings", user_id, org_id)