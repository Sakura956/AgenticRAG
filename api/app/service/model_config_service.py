"""模型配置业务逻辑：CRUD + 加密存储 + 脱敏返回（支持个人 / 组织范围）。"""
import logging

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.repo.crypto import decrypt_secret, encrypt_secret
from app.repo.repositories.model_config_repo import ModelConfigRepo
from app.repo.db.models import ModelConfig
from app.repo.queue import enqueue_rebuild_embeddings
from app.types.model_config import (
    ModelConfigCreate,
    ModelConfigResponse,
    ModelConfigUpdate,
)

logger = logging.getLogger(__name__)

# embedding 配置指纹：默认配置变化后若与变更前不同，说明后续检索/入库会换模型，
# 必须重建旧向量（不同模型的向量维度/语义空间不兼容）
_EmbeddingFingerprint = tuple[str, str, str]


def _mask_api_key(api_key_encrypted: str) -> str:
    """把加密的 API Key 脱敏为「****末四位」的形式。"""
    plain = decrypt_secret(api_key_encrypted)
    if len(plain) <= 4:
        return "****"
    return f"****{plain[-4:]}"


def _mask_optional(api_key_encrypted: str | None) -> str | None:
    """可空的脱敏：None → None，否则复用 _mask_api_key。"""
    if api_key_encrypted is None:
        return None
    return _mask_api_key(api_key_encrypted)


def _to_response(config: ModelConfig) -> ModelConfigResponse:
    """把 ORM 模型转成脱敏后的响应模型。"""
    return ModelConfigResponse(
        id=config.id,
        org_id=config.org_id,
        label=config.label,
        base_url=config.base_url,
        api_key_masked=_mask_api_key(config.api_key_encrypted),
        model_name=config.model_name,
        embedding_model_name=config.embedding_model_name,
        embedding_base_url=config.embedding_base_url,
        embedding_api_key_masked=_mask_optional(config.embedding_api_key_encrypted),
        is_default=config.is_default,
        created_at=config.created_at,
        updated_at=config.updated_at,
    )


class ModelConfigService:
    """模型配置的业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = ModelConfigRepo(db)

    @staticmethod
    def _ensure_org_write(org_id: int | None, role: str | None) -> None:
        """组织范围的写操作仅 owner 允许；个人范围不受影响。"""
        if org_id is not None and role != "owner":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅组织管理员可管理组织模型配置",
            )

    async def list(
        self, user_id: int, org_id: int | None = None
    ) -> list[ModelConfigResponse]:
        """列出某范围的全部配置（脱敏）。"""
        configs = await self.repo.list_by_scope(user_id, org_id)
        return [_to_response(c) for c in configs]

    async def create(
        self,
        user_id: int,
        req: ModelConfigCreate,
        org_id: int | None = None,
        role: str | None = None,
    ) -> ModelConfigResponse:
        """创建配置；首条配置自动设为默认，显式 is_default 时抢占默认。"""
        self._ensure_org_write(org_id, role)
        before = await self._embedding_fingerprint(user_id, org_id)
        existing = await self.repo.list_by_scope(user_id, org_id)
        make_default = req.is_default or not existing

        if make_default:
            # 保证同一范围有且只有一条默认配置
            await self.repo.clear_defaults(user_id, org_id)

        config = ModelConfig(
            user_id=user_id,
            org_id=org_id,
            label=req.label,
            base_url=req.base_url,
            api_key_encrypted=encrypt_secret(req.api_key),
            model_name=req.model_name,
            embedding_model_name=req.embedding_model_name,
            embedding_base_url=req.embedding_base_url,
            embedding_api_key_encrypted=(
                encrypt_secret(req.embedding_api_key) if req.embedding_api_key else None
            ),
            is_default=make_default,
        )
        await self.repo.add(config)
        await self.db.commit()
        await self.db.refresh(config)
        await self._rebuild_if_embedding_changed(user_id, org_id, before)
        return _to_response(config)

    async def get(
        self, user_id: int, config_id: int, org_id: int | None = None
    ) -> ModelConfigResponse:
        """查询单条配置（脱敏，成员可只读查看组织配置）。"""
        config = await self._require_config(user_id, config_id, org_id)
        return _to_response(config)

    async def update(
        self,
        user_id: int,
        config_id: int,
        req: ModelConfigUpdate,
        org_id: int | None = None,
        role: str | None = None,
    ) -> ModelConfigResponse:
        """更新配置：只更新传入的字段，api_key 空则保持原值。"""
        self._ensure_org_write(org_id, role)
        before = await self._embedding_fingerprint(user_id, org_id)
        config = await self._require_config(user_id, config_id, org_id)
        data = req.model_dump(exclude_unset=True)

        # api_key 仅在显式传入非空值时才会覆盖
        if "api_key" in data and data["api_key"] is not None:
            config.api_key_encrypted = encrypt_secret(data["api_key"])

        # 必填字段：只在显式传入且非空时覆盖
        for field in ("label", "base_url", "model_name"):
            if field in data and data[field] is not None:
                setattr(config, field, data[field])

        # embedding_model_name 允许置空（null 表示「不使用 embedding 模型」）
        if "embedding_model_name" in data:
            config.embedding_model_name = data["embedding_model_name"]

        # embedding_base_url 允许置空（null 表示复用 chat 的 base_url）
        if "embedding_base_url" in data:
            config.embedding_base_url = data["embedding_base_url"]

        # embedding_api_key：传入非空则覆盖，传入 null 则清空（复用 chat 的 key）
        if "embedding_api_key" in data:
            config.embedding_api_key_encrypted = (
                encrypt_secret(data["embedding_api_key"]) if data["embedding_api_key"] else None
            )

        # 设为默认：先清空该范围其他默认，再置当前为默认
        if data.get("is_default") is True:
            await self.repo.clear_defaults(user_id, org_id)
            config.is_default = True

        await self.db.commit()
        await self.db.refresh(config)
        await self._rebuild_if_embedding_changed(user_id, org_id, before)
        return _to_response(config)

    async def delete(
        self,
        user_id: int,
        config_id: int,
        org_id: int | None = None,
        role: str | None = None,
    ) -> None:
        """软删除一条配置；若删除的是默认配置，自动把剩余最新一条设为默认。"""
        self._ensure_org_write(org_id, role)
        before = await self._embedding_fingerprint(user_id, org_id)
        config = await self._require_config(user_id, config_id, org_id)
        was_default = config.is_default
        await self.repo.soft_delete(config)

        if was_default:
            remaining = await self.repo.list_by_scope(user_id, org_id)
            if remaining:
                remaining[0].is_default = True

        await self.db.commit()
        await self._rebuild_if_embedding_changed(user_id, org_id, before)

    async def _embedding_fingerprint(
        self, user_id: int, org_id: int | None
    ) -> _EmbeddingFingerprint:
        """返回当前范围「实际生效」的 embedding 配置指纹。"""
        config = await self.repo.get_default(user_id, org_id)
        if config is not None:
            base_url = config.embedding_base_url or config.base_url
            api_key = config.embedding_api_key_encrypted or config.api_key_encrypted
            if base_url and api_key and config.embedding_model_name:
                return ("embedding", base_url.rstrip("/"), config.embedding_model_name)

        settings = get_settings()
        if (
            settings.DEFAULT_EMBEDDING_BASE_URL
            and settings.DEFAULT_EMBEDDING_API_KEY
            and settings.DEFAULT_EMBEDDING_MODEL
        ):
            return (
                "embedding",
                settings.DEFAULT_EMBEDDING_BASE_URL.rstrip("/"),
                settings.DEFAULT_EMBEDDING_MODEL,
            )
        return ("fallback", "", "")

    async def _rebuild_if_embedding_changed(
        self,
        user_id: int,
        org_id: int | None,
        before: _EmbeddingFingerprint,
    ) -> None:
        """embedding 配置变化时投递对应范围的后台重建任务。"""
        after = await self._embedding_fingerprint(user_id, org_id)
        if after == before:
            return
        try:
            await enqueue_rebuild_embeddings(
                user_id=user_id if org_id is None else None,
                org_id=org_id,
            )
            logger.info(
                "范围 user_id=%s org_id=%s 的 embedding 配置已变化（%s → %s），已投递向量重建任务",
                user_id,
                org_id,
                before,
                after,
            )
        except Exception:  # noqa: BLE001 - 队列不可用时不应影响配置保存结果
            logger.warning(
                "向量重建任务投递失败 user_id=%s org_id=%s，请检查 Redis / worker",
                user_id,
                org_id,
                exc_info=True,
            )

    async def _require_config(
        self, user_id: int, config_id: int, org_id: int | None
    ) -> ModelConfig:
        """校验配置存在于当前范围，否则抛 404。"""
        config = await self.repo.get_in_scope(user_id, config_id, org_id)
        if config is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="模型配置不存在"
            )
        return config
