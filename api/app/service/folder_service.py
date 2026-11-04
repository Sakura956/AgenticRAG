"""文件夹业务逻辑：CRUD（含归属校验）。"""
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.document_repo import DocumentRepo
from app.repo.repositories.folder_repo import FolderRepo
from app.repo.db.models import Folder
from app.repo.queue import enqueue_cleanup_document
from app.types.folder import FolderCreate, FolderResponse, FolderUpdate


def _to_response(folder: Folder) -> FolderResponse:
    """把 ORM 模型转成响应模型。"""
    return FolderResponse(
        id=folder.id,
        name=folder.name,
        description=folder.description,
        created_at=folder.created_at,
        updated_at=folder.updated_at,
    )


class FolderService:
    """文件夹相关的业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = FolderRepo(db)

    async def list(self, user_id: int) -> list[FolderResponse]:
        """列出某用户的全部文件夹。"""
        folders = await self.repo.list_by_user(user_id)
        return [_to_response(f) for f in folders]

    async def create(self, user_id: int, req: FolderCreate) -> FolderResponse:
        """创建文件夹。"""
        folder = await self.repo.create(user_id, req.name, req.description)
        await self.db.commit()
        await self.db.refresh(folder)
        return _to_response(folder)

    async def update(
        self, user_id: int, folder_id: int, req: FolderUpdate
    ) -> FolderResponse:
        """更新文件夹：只更新传入的字段，description 允许置空。"""
        folder = await self._require_owned_folder(user_id, folder_id)
        data = req.model_dump(exclude_unset=True)

        if "name" in data and data["name"] is not None:
            folder.name = data["name"]
        if "description" in data:
            # 显式传入的 description 直接覆盖（含 None 表示清空）
            folder.description = data["description"]

        await self.db.commit()
        await self.db.refresh(folder)
        return _to_response(folder)

    async def delete(self, user_id: int, folder_id: int) -> None:
        """软删除文件夹，并级联删除其下文档、投递向量清理任务。

        不级联会留下「文件夹已删、文档仍参与全库检索」的孤儿数据。
        先统一提交软删标记，再投递清理任务，保证 worker 执行时文档已是删除状态；
        正在入库的文档会在 IndexService 的删除竞态保护处自动放弃。
        """
        folder = await self._require_owned_folder(user_id, folder_id)

        doc_repo = DocumentRepo(self.db)
        documents = await doc_repo.list_by_user(user_id, folder_id)
        for doc in documents:
            await doc_repo.soft_delete(doc)
        await self.repo.soft_delete(folder)
        await self.db.commit()

        for doc in documents:
            await enqueue_cleanup_document(doc.id)

    async def _require_owned_folder(self, user_id: int, folder_id: int) -> Folder:
        """校验文件夹存在且归属当前用户，否则抛 404。"""
        folder = await self.repo.get_by_id(user_id, folder_id)
        if folder is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="文件夹不存在"
            )
        return folder