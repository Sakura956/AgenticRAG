"""文档业务逻辑：上传（校验 → 落盘 → 建记录 → 投递任务）与查询。"""
import hashlib
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, status, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.repo.repositories.document_repo import DocumentRepo
from app.repo.repositories.folder_repo import FolderRepo
from app.repo.db.models import Document
from app.repo.queue import enqueue_cleanup_document, enqueue_index_document
from app.types.document import DocumentResponse, DocumentStatus

settings = get_settings()


def _to_response(doc: Document) -> DocumentResponse:
    """把 ORM 模型转成响应模型。"""
    return DocumentResponse(
        id=doc.id,
        folder_id=doc.folder_id,
        filename=doc.filename,
        file_ext=doc.file_ext,
        file_size=doc.file_size,
        file_hash=doc.file_hash,
        parse_status=DocumentStatus(doc.parse_status),
        chunk_count=doc.chunk_count,
        indexed_at=doc.indexed_at,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


class DocumentService:
    """文档相关的业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.doc_repo = DocumentRepo(db)

    async def list(
        self, user_id: int, folder_id: int | None = None
    ) -> list[DocumentResponse]:
        """列出某用户的文档（可选按文件夹过滤）。"""
        docs = await self.doc_repo.list_by_user(user_id, folder_id)
        return [_to_response(d) for d in docs]

    async def get(self, user_id: int, document_id: int) -> DocumentResponse:
        """查询单条文档（校验归属）。"""
        doc = await self.doc_repo.get_owned(user_id, document_id)
        if doc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在"
            )
        return _to_response(doc)

    async def upload(
        self, user_id: int, file: UploadFile, folder_id: int | None = None
    ) -> DocumentResponse:
        """上传文档：校验扩展名 → 计算 SHA-256 → 落盘 → 建记录 → 投递入库任务。"""
        filename = file.filename or "unnamed"
        ext = Path(filename).suffix.lower()

        # 1) 扩展名校验
        if ext not in settings.allowed_extension_list:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"不支持的文件格式：{ext}，允许：{sorted(settings.allowed_extension_list)}",
            )

        # 2) 校验文件夹归属
        if folder_id is not None:
            folder = await FolderRepo(self.db).get_by_id(user_id, folder_id)
            if folder is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="文件夹不存在"
                )

        # 3) 读取内容并计算哈希 / 大小
        content = await file.read()
        if len(content) > settings.MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="文件超过大小限制",
            )
        file_hash = hashlib.sha256(content).hexdigest()

        # 4) 文件级去重
        if await self.doc_repo.find_active_by_hash(user_id, file_hash) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="文件已存在"
            )

        # 4.5) 同名更新：同用户 / 同文件夹下存在同名旧文档（内容已变化）时，
        #      软删旧文档并投递清理任务，随后再创建新文档（保证旧向量不残留在检索里）
        old_docs = await self.doc_repo.find_active_by_filename(
            user_id, filename, folder_id
        )
        if old_docs:
            for old in old_docs:
                await self.doc_repo.soft_delete(old)
            await self.db.commit()
            for old in old_docs:
                await enqueue_cleanup_document(old.id)

        # 5) 落盘
        storage_dir = Path(settings.STORAGE_DIR) / f"user_{user_id}"
        storage_dir.mkdir(parents=True, exist_ok=True)
        storage_name = f"{uuid4().hex}{ext}"
        storage_path = storage_dir / storage_name
        storage_path.write_bytes(content)

        # 6) 建文档记录（状态 pending）
        document = await self.doc_repo.add(
            Document(
                user_id=user_id,
                folder_id=folder_id,
                filename=filename,
                file_ext=ext,
                file_size=len(content),
                file_hash=file_hash,
                storage_path=str(storage_path),
                parse_status=DocumentStatus.PENDING.value,
            )
        )
        await self.db.commit()
        await self.db.refresh(document)

        # 7) 投递异步入库任务
        await enqueue_index_document(document.id)

        return _to_response(document)

    async def delete(self, user_id: int, document_id: int) -> None:
        """删除文档：校验归属 → 软删记录 → 投递后台任务清理向量与切片。"""
        doc = await self.doc_repo.get_owned(user_id, document_id)
        if doc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在"
            )
        await self.doc_repo.soft_delete(doc)
        await self.db.commit()
        await enqueue_cleanup_document(doc.id)