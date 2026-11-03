"""ARQ worker 配置。

启动方式（在 api/ 目录下执行）：
    arq app.worker.run.WorkerSettings
"""
from arq.connections import RedisSettings

from app.config.settings import get_settings
from app.worker.tasks import cleanup_document, index_document, rebuild_embeddings

settings = get_settings()


async def startup(ctx: dict) -> None:
    """worker 启动钩子（暂无额外初始化）。"""


async def shutdown(ctx: dict) -> None:
    """worker 退出钩子（暂无资源需主动释放）。"""


class WorkerSettings:
    """ARQ 运行时配置。"""

    # 注册后台任务函数
    functions = [index_document, cleanup_document, rebuild_embeddings]
    # 连接 Redis 的连接参数（与 API 侧投递用同一 DSN）
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    # 任务失败重试次数
    max_tries = 3
    # 单任务最长执行时间（秒），给大 PDF 解析留足余量
    job_timeout = 600
    on_startup = startup
    on_shutdown = shutdown