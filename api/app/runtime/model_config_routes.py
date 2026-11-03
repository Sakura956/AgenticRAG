"""模型配置路由：CRUD（读接口返回脱敏 api_key）。"""
from fastapi import APIRouter, Depends, status

from app.runtime.deps import DBSession, get_current_user
from app.service.model_config_service import ModelConfigService
from app.types.auth import UserResponse
from app.types.model_config import (
    ModelConfigCreate,
    ModelConfigResponse,
    ModelConfigUpdate,
)

router = APIRouter(prefix="/model-configs", tags=["模型配置"])


@router.get("", response_model=list[ModelConfigResponse], summary="模型配置列表")
async def list_configs(
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> list[ModelConfigResponse]:
    """列出当前用户的全部模型配置（api_key 脱敏）。"""
    return await ModelConfigService(db).list(user.id)


@router.post(
    "",
    response_model=ModelConfigResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建模型配置",
)
async def create_config(
    req: ModelConfigCreate,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> ModelConfigResponse:
    """创建模型配置，api_key 加密存储、脱敏返回。"""
    return await ModelConfigService(db).create(user.id, req)


@router.get("/{config_id}", response_model=ModelConfigResponse, summary="查询模型配置")
async def get_config(
    config_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> ModelConfigResponse:
    """查询单条模型配置。"""
    return await ModelConfigService(db).get(user.id, config_id)


@router.put("/{config_id}", response_model=ModelConfigResponse, summary="更新模型配置")
async def update_config(
    config_id: int,
    req: ModelConfigUpdate,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> ModelConfigResponse:
    """更新模型配置（仅更新传入字段）。"""
    return await ModelConfigService(db).update(user.id, config_id, req)


@router.delete(
    "/{config_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除模型配置",
)
async def delete_config(
    config_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """软删除一条模型配置。"""
    await ModelConfigService(db).delete(user.id, config_id)