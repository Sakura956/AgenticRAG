"""模型配置数据访问层：只负责 model_configs 表的读写。

范围约定：org_id 为 None 表示个人配置（按 user_id 隔离）；非空表示组织配置
（按 org_id 隔离，同组织成员看到同一套配置）。
"""
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import ModelConfig


class ModelConfigRepo:
    """model_configs 表的查询与写入。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _scope_conditions(self, user_id: int, org_id: int | None) -> list:
        """构造范围过滤条件。"""
        if org_id is None:
            return [ModelConfig.user_id == user_id, ModelConfig.org_id.is_(None)]
        return [ModelConfig.org_id == org_id]

    async def list_by_scope(
        self, user_id: int, org_id: int | None = None
    ) -> list[ModelConfig]:
        """列出某范围的全部未删除配置（默认配置排最前）。"""
        stmt = (
            select(ModelConfig)
            .where(
                *self._scope_conditions(user_id, org_id),
                ModelConfig.is_deleted.is_(False),
            )
            .order_by(ModelConfig.is_default.desc(), ModelConfig.created_at.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_in_scope(
        self, user_id: int, config_id: int, org_id: int | None = None
    ) -> ModelConfig | None:
        """按主键查询某范围的一条未删除配置。"""
        stmt = select(ModelConfig).where(
            ModelConfig.id == config_id,
            *self._scope_conditions(user_id, org_id),
            ModelConfig.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_default(
        self, user_id: int, org_id: int | None = None
    ) -> ModelConfig | None:
        """查询某范围的默认配置（若存在）。"""
        stmt = select(ModelConfig).where(
            *self._scope_conditions(user_id, org_id),
            ModelConfig.is_default.is_(True),
            ModelConfig.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def clear_defaults(self, user_id: int, org_id: int | None = None) -> None:
        """把某范围所有未删除配置的 is_default 置为 False。"""
        stmt = (
            update(ModelConfig)
            .where(
                *self._scope_conditions(user_id, org_id),
                ModelConfig.is_deleted.is_(False),
            )
            .values(is_default=False)
        )
        await self.db.execute(stmt)

    async def add(self, config: ModelConfig) -> ModelConfig:
        """新增配置并 flush 以拿到自增主键。"""
        self.db.add(config)
        await self.db.flush()
        return config

    async def soft_delete(self, config: ModelConfig) -> None:
        """软删除一条配置。"""
        config.is_deleted = True
        await self.db.flush()
