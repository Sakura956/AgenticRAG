"""系统全局默认大模型配置数据访问层：只负责 system_default_models 单行表。"""
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import SystemDefaultModel

# 单行配置固定主键
_SINGLETON_ID = 1


class SystemDefaultModelRepo:
    """system_default_models 表的读写（单行，id 固定为 1）。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(self) -> SystemDefaultModel | None:
        """读取全局默认模型配置，未配置返回 None。"""
        stmt = select(SystemDefaultModel).where(SystemDefaultModel.id == _SINGLETON_ID)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert(
        self,
        *,
        base_url: str,
        model_name: str,
        api_key_encrypted: str,
        updated_by: int | None,
    ) -> SystemDefaultModel:
        """存在则更新、不存在则插入 id=1 的单行配置（不 commit）。"""
        config = await self.get()
        if config is None:
            config = SystemDefaultModel(
                id=_SINGLETON_ID,
                base_url=base_url,
                model_name=model_name,
                api_key_encrypted=api_key_encrypted,
                updated_by=updated_by,
            )
            self.db.add(config)
        else:
            config.base_url = base_url
            config.model_name = model_name
            config.api_key_encrypted = api_key_encrypted
            config.updated_by = updated_by
        await self.db.flush()
        return config

    async def delete(self) -> None:
        """删除单行配置（清空全局默认模型），不存在时无副作用。"""
        await self.db.execute(
            delete(SystemDefaultModel).where(SystemDefaultModel.id == _SINGLETON_ID)
        )
        await self.db.flush()
