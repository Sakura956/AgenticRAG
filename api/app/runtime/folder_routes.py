"""文件夹路由：CRUD。"""
from fastapi import APIRouter, Depends, status

from app.runtime.deps import DBSession, get_current_user
from app.service.folder_service import FolderService
from app.types.auth import UserResponse
from app.types.folder import FolderCreate, FolderResponse, FolderUpdate

router = APIRouter(prefix="/folders", tags=["知识库文件夹"])


@router.get("", response_model=list[FolderResponse], summary="文件夹列表")
async def list_folders(
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> list[FolderResponse]:
    """列出当前用户的全部文件夹。"""
    return await FolderService(db).list(user.id)


@router.post(
    "",
    response_model=FolderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建文件夹",
)
async def create_folder(
    req: FolderCreate,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> FolderResponse:
    """创建文件夹。"""
    return await FolderService(db).create(user.id, req)


@router.put("/{folder_id}", response_model=FolderResponse, summary="更新文件夹")
async def update_folder(
    folder_id: int,
    req: FolderUpdate,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> FolderResponse:
    """更新文件夹（仅更新传入字段）。"""
    return await FolderService(db).update(user.id, folder_id, req)


@router.delete(
    "/{folder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除文件夹",
)
async def delete_folder(
    folder_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """软删除文件夹。"""
    await FolderService(db).delete(user.id, folder_id)