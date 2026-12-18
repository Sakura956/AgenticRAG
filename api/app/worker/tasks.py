"""ARQ 任务函数：文档解析 → 切分 → embedding → 双写入库。"""
from app.repo.db.database import SessionLocal
from app.service.cleanup_service import CleanupService
from app.service.index_service import IndexService
from app.service.rebuild_service import RebuildService


async def index_document(ctx: dict, document_id: int) -> None:
    """对单个文档执行完整入库管线。

    ARQ worker 在独立进程运行，这里自己创建数据库会话；业务逻辑复用 service 层
    的 IndexService，与 API 侧保持同一套分层约束。
    """
    async with SessionLocal() as db:
        await IndexService(db).run(document_id)


async def cleanup_document(ctx: dict, document_id: int) -> None:
    """删除单个文档的向量与切片（幂等，可安全重试）。"""
    async with SessionLocal() as db:
        await CleanupService(db).cleanup_document(document_id)


async def rebuild_embeddings(
    ctx: dict, user_id: int | None = None, org_id: int | None = None
) -> None:
    """embedding 配置变更后，用新模型重建个人 / 组织范围的全部向量。"""
    async with SessionLocal() as db:
        await RebuildService(db).rebuild_scope_embeddings(
            user_id=user_id, org_id=org_id
        )