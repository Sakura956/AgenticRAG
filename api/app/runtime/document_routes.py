"""文档路由：上传 / 列表 / 查询。"""
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status

from app.runtime.deps import DBSession, get_current_user
from app.service.document_service import DocumentService
from app.types.auth import UserResponse
from app.types.document import DocumentResponse

router = APIRouter(prefix="/documents", tags=["知识库文档"])


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="上传文档",
)
async def upload_document(
    db: DBSession,
    file: UploadFile = File(...),
    folder_id: int | None = Form(default=None, description="目标文件夹 id，空表示根目录"),
    user: UserResponse = Depends(get_current_user),
) -> DocumentResponse:
    """上传文档：落盘、建记录后投递异步入库任务，立即返回文档 id。"""
    return await DocumentService(db).upload(user.id, file, folder_id)


@router.get("", response_model=list[DocumentResponse], summary="文档列表")
async def list_documents(
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
    folder_id: int | None = Query(default=None, description="按文件夹过滤，空表示全部"),
) -> list[DocumentResponse]:
    """列出当前用户的文档（可选按文件夹过滤）。"""
    return await DocumentService(db).list(user.id, folder_id)


@router.get("/{document_id}", response_model=DocumentResponse, summary="查询文档")
async def get_document(
    document_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> DocumentResponse:
    """查询单条文档（校验归属）。"""
    return await DocumentService(db).get(user.id, document_id)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除文档",
)
async def delete_document(
    document_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """软删文档并投递后台任务清理其向量与切片。"""
    await DocumentService(db).delete(user.id, document_id)