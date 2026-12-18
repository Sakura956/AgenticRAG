"""共享的 embedder 构建逻辑。

index_service（入库）、retrieval_service（检索）与 rebuild_service（重建）都需要
按同一套规则解析 embedding 提供方：

- 个人范围（org_id=None）：用户个人默认配置 → 系统默认 → 确定性伪向量；
- 组织范围（org_id 非空）：组织默认配置 → 系统默认 → 确定性伪向量
  （不回退到任何成员的个人配置，避免隐式依赖个人 key）。
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.repo.clients import embedding as embedding_repo
from app.repo.crypto import decrypt_secret
from app.repo.repositories.model_config_repo import ModelConfigRepo


async def resolve_embedder(db: AsyncSession, user_id: int, org_id: int | None = None):
    """按「范围默认配置 → 系统默认 → 降级伪向量」三档返回一个 embedder。"""
    config = await ModelConfigRepo(db).get_default(user_id, org_id)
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
