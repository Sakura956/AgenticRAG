"""文档业务逻辑：上传（校验 → 落盘 → 建记录 → 投递任务）与查询。

范围约定：org_id 为 None 表示个人空间，非空表示组织知识库。
"""
import hashlib
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, status, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.repo.repositories.document_repo import DocumentRepo
from app.repo.repositories.folder_repo import FolderRepo
from app.repo.repositories.user_repo import UserRepo
from app.repo.db.models import Document, User
from app.repo.queue import enqueue_cleanup_document, enqueue_index_document
from app.types.document import DocumentResponse, DocumentStatus

settings = get_settings()


def _uploader_fields(uploader: User | None) -> tuple[str | None, str | None]:
    """返回上传者（昵称, 邮箱），用户不存在时均为 None。"""
    if uploader is None:
        return None, None
    nickname = (uploader.nickname or "").strip() or uploader.email.split("@", 1)[0]
    return nickname, uploader.email


def _to_response(
    doc: Document, uploader: User | None = None
) -> DocumentResponse:
    """把 ORM 模型转成响应模型（附带上传者昵称 / 邮箱）。"""
    nickname, uploader_email = _uploader_fields(uploader)
    return DocumentResponse(
        id=doc.id,
        user_id=doc.user_id,
        org_id=doc.org_id,
        scope="org" if doc.org_id is not None else "personal",
        uploader_nickname=nickname,
        uploader_email=uploader_email,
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
        self,
        user_id: int,
        folder_id: int | None = None,
        org_id: int | None = None,
    ) -> list[DocumentResponse]:
        """列出某范围的文档（可选按文件夹过滤）。"""
        docs = await self.doc_repo.list_by_scope(
            user_id, org_id=org_id, folder_id=folder_id
        )
        user_repo = UserRepo(self.db)
        users = {
            u.id: u
            for u in await user_repo.get_by_ids(list({d.user_id for d in docs}))
        }
        return [_to_response(d, users.get(d.user_id)) for d in docs]

    async def get(
        self, user_id: int, document_id: int, org_id: int | None = None
    ) -> DocumentResponse:
        """查询单条文档（校验范围归属）。"""
        doc = await self.doc_repo.get_in_scope(user_id, document_id, org_id)
        if doc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在"
            )
        uploader = await UserRepo(self.db).get_by_id(doc.user_id)
        return _to_response(doc, uploader)

    async def upload(
        self,
        user_id: int,
        file: UploadFile,
        folder_id: int | None = None,
        org_id: int | None = None,
        role: str | None = None,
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

        # 2) 校验文件夹归属（组织文件夹对成员可见，个人文件夹仅本人）
        if folder_id is not None:
            folder = await FolderRepo(self.db).get_in_scope(
                user_id, folder_id, org_id
            )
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

        # 4) 文件级去重（按范围：个人与组织互不影响）
        if (
            await self.doc_repo.find_active_by_hash(
                user_id, file_hash, org_id=org_id
            )
            is not None
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="文件已存在"
            )

        # 4.5) 同名更新：同范围 / 同文件夹下存在同名旧文档时软删并清理
        old_docs = await self.doc_repo.find_active_by_filename(
            user_id, filename, folder_id, org_id=org_id
        )
        if old_docs:
            # 组织空间不允许普通成员通过同名上传覆盖他人文档
            if (
                org_id is not None
                and role != "owner"
                and any(old.user_id != user_id for old in old_docs)
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="同名文档已存在且由其他成员上传，请重命名后再上传",
                )
            for old in old_docs:
                await self.doc_repo.soft_delete(old)
            await self.db.commit()
            for old in old_docs:
                await enqueue_cleanup_document(old.id)

        # 5) 落盘：个人在 user_{id}，组织在 org_{org_id}
        if org_id is None:
            storage_dir = Path(settings.STORAGE_DIR) / f"user_{user_id}"
        else:
            storage_dir = Path(settings.STORAGE_DIR) / f"org_{org_id}"
        storage_dir.mkdir(parents=True, exist_ok=True)
        storage_name = f"{uuid4().hex}{ext}"
        storage_path = storage_dir / storage_name
        storage_path.write_bytes(content)

        # 6) 建文档记录（状态 pending），user_id 始终记录上传者
        document = await self.doc_repo.add(
            Document(
                user_id=user_id,
                org_id=org_id,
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

        uploader = await UserRepo(self.db).get_by_id(user_id)
        return _to_response(document, uploader)

    async def delete(
        self,
        user_id: int,
        document_id: int,
        org_id: int | None = None,
        role: str | None = None,
    ) -> None:
        """删除文档：组织文档允许 owner 或上传者本人删除，个人文档仅本人。"""
        doc = await self.doc_repo.get_in_scope(user_id, document_id, org_id)
        if doc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="文档不存在"
            )
        if org_id is not None and role != "owner" and doc.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只能删除自己上传的组织文档",
            )
        await self.doc_repo.soft_delete(doc)
        await self.db.commit()
        await enqueue_cleanup_document(doc.id)
