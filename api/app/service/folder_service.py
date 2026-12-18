"""文件夹业务逻辑：CRUD（含范围归属与角色校验）。"""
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
        user_id=folder.user_id,
        org_id=folder.org_id,
        scope="org" if folder.org_id is not None else "personal",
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

    async def list(
        self, user_id: int, org_id: int | None = None
    ) -> list[FolderResponse]:
        """列出当前范围（个人 / 组织）的全部文件夹。"""
        folders = await self.repo.list_by_scope(user_id, org_id)
        return [_to_response(f) for f in folders]

    async def create(
        self,
        user_id: int,
        req: FolderCreate,
        org_id: int | None = None,
    ) -> FolderResponse:
        """创建文件夹（组织范围由成员创建，user_id 记录创建者）。"""
        folder = await self.repo.create(
            user_id, req.name, req.description, org_id=org_id
        )
        await self.db.commit()
        await self.db.refresh(folder)
        return _to_response(folder)

    async def update(
        self,
        user_id: int,
        folder_id: int,
        req: FolderUpdate,
        org_id: int | None = None,
        role: str | None = None,
    ) -> FolderResponse:
        """更新文件夹：组织文件夹仅 owner 可修改。"""
        if org_id is not None and role != "owner":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅组织管理员可修改组织文件夹",
            )
        folder = await self._require_folder(user_id, folder_id, org_id)
        data = req.model_dump(exclude_unset=True)

        if "name" in data and data["name"] is not None:
            folder.name = data["name"]
        if "description" in data:
            # 显式传入的 description 直接覆盖（含 None 表示清空）
            folder.description = data["description"]

        await self.db.commit()
        await self.db.refresh(folder)
        return _to_response(folder)

    async def delete(
        self,
        user_id: int,
        folder_id: int,
        org_id: int | None = None,
        role: str | None = None,
    ) -> None:
        """软删除文件夹，并级联删除其下文档、投递向量清理任务。

        组织文件夹会级联删除全体成员上传的文档，因此仅 owner 可执行；
        删除按范围查询文档，不能只看当前操作者的 user_id。
        """
        if org_id is not None and role != "owner":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅组织管理员可删除组织文件夹",
            )
        folder = await self._require_folder(user_id, folder_id, org_id)

        doc_repo = DocumentRepo(self.db)
        documents = await doc_repo.list_by_scope(
            user_id, org_id=org_id, folder_id=folder_id
        )
        for doc in documents:
            await doc_repo.soft_delete(doc)
        await self.repo.soft_delete(folder)
        await self.db.commit()

        for doc in documents:
            await enqueue_cleanup_document(doc.id)

    async def _require_folder(
        self, user_id: int, folder_id: int, org_id: int | None = None
    ) -> Folder:
        """校验文件夹存在于当前范围，否则抛 404。"""
        folder = await self.repo.get_in_scope(user_id, folder_id, org_id)
        if folder is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="文件夹不存在"
            )
        return folder
