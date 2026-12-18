"""文件夹路由：CRUD（支持 X-Org-Id 切换个人 / 组织工作区）。"""
from fastapi import APIRouter, status

from app.runtime.deps import DBSession, WorkspaceDep
from app.service.folder_service import FolderService
from app.types.folder import FolderCreate, FolderResponse, FolderUpdate

router = APIRouter(prefix="/folders", tags=["知识库文件夹"])


@router.get("", response_model=list[FolderResponse], summary="文件夹列表")
async def list_folders(
    db: DBSession,
    workspace: WorkspaceDep,
) -> list[FolderResponse]:
    """列出当前工作区（个人 / 组织）的全部文件夹。"""
    return await FolderService(db).list(
        workspace.user_id, org_id=workspace.org_id
    )


@router.post(
    "",
    response_model=FolderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建文件夹",
)
async def create_folder(
    req: FolderCreate,
    db: DBSession,
    workspace: WorkspaceDep,
) -> FolderResponse:
    """在当前工作区创建文件夹。"""
    return await FolderService(db).create(
        workspace.user_id, req, org_id=workspace.org_id
    )


@router.put("/{folder_id}", response_model=FolderResponse, summary="更新文件夹")
async def update_folder(
    folder_id: int,
    req: FolderUpdate,
    db: DBSession,
    workspace: WorkspaceDep,
) -> FolderResponse:
    """更新文件夹（组织文件夹仅 owner 可修改）。"""
    return await FolderService(db).update(
        workspace.user_id,
        folder_id,
        req,
        org_id=workspace.org_id,
        role=workspace.role,
    )


@router.delete(
    "/{folder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除文件夹",
)
async def delete_folder(
    folder_id: int,
    db: DBSession,
    workspace: WorkspaceDep,
) -> None:
    """软删除文件夹（组织文件夹仅 owner 可删除）。"""
    await FolderService(db).delete(
        workspace.user_id,
        folder_id,
        org_id=workspace.org_id,
        role=workspace.role,
    )
