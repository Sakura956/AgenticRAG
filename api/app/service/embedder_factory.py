"""共享的 embedder 构建逻辑。

index_service（入库）与 retrieval_service（检索）都需要按同一套规则解析 embedding
提供方：优先用户默认配置的 embedding 专用字段 → 其次系统默认 embedding（.env）→
最后降级为确定性伪向量。抽到这里避免两处复制粘贴、后续规则变更只改一处。
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.repo.clients import embedding as embedding_repo
from app.repo.crypto import decrypt_secret
from app.repo.repositories.model_config_repo import ModelConfigRepo


async def resolve_embedder(db: AsyncSession, user_id: int):
    """按「用户配置 → 系统默认 → 降级伪向量」三档返回一个 embedder。"""
    config = await ModelConfigRepo(db).get_default(user_id)
    if config is not None:
        emb_base_url = config.embedding_base_url or config.base_url
        emb_api_key = config.embedding_api_key_encrypted or config.api_key_encrypted
        emb_model = config.embedding_model_name
        if emb_base_url and emb_api_key and emb_model:
            return embedding_repo.build_embedder(
                emb_base_url, decrypt_secret(emb_api_key), emb_model
            )

    settings = get_settings()
    if (
        settings.DEFAULT_EMBEDDING_BASE_URL
        and settings.DEFAULT_EMBEDDING_API_KEY
        and settings.DEFAULT_EMBEDDING_MODEL
    ):
        return embedding_repo.build_embedder(
            settings.DEFAULT_EMBEDDING_BASE_URL,
            settings.DEFAULT_EMBEDDING_API_KEY,
            settings.DEFAULT_EMBEDDING_MODEL,
        )

    return embedding_repo.build_embedder(None, None, None)
