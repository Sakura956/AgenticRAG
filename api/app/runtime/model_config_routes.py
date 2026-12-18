"""模型配置路由：CRUD（支持 X-Org-Id 切换个人 / 组织配置，api_key 脱敏返回）。"""
from fastapi import APIRouter, status

from app.runtime.deps import DBSession, WorkspaceDep
from app.service.model_config_service import ModelConfigService
from app.types.model_config import (
    ModelConfigCreate,
    ModelConfigResponse,
    ModelConfigUpdate,
)

router = APIRouter(prefix="/model-configs", tags=["模型配置"])


@router.get("", response_model=list[ModelConfigResponse], summary="模型配置列表")
async def list_configs(
    db: DBSession,
    workspace: WorkspaceDep,
) -> list[ModelConfigResponse]:
    """列出当前工作区的模型配置（成员可只读查看组织配置）。"""
    return await ModelConfigService(db).list(
        workspace.user_id, org_id=workspace.org_id
    )


@router.post(
    "",
    response_model=ModelConfigResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建模型配置",
)
async def create_config(
    req: ModelConfigCreate,
    db: DBSession,
    workspace: WorkspaceDep,
) -> ModelConfigResponse:
    """创建模型配置（组织配置仅 owner 可写）。"""
    return await ModelConfigService(db).create(
        workspace.user_id,
        req,
        org_id=workspace.org_id,
        role=workspace.role,
    )


@router.get("/{config_id}", response_model=ModelConfigResponse, summary="查询模型配置")
async def get_config(
    config_id: int,
    db: DBSession,
    workspace: WorkspaceDep,
) -> ModelConfigResponse:
    """查询单条模型配置。"""
    return await ModelConfigService(db).get(
        workspace.user_id, config_id, org_id=workspace.org_id
    )


@router.put("/{config_id}", response_model=ModelConfigResponse, summary="更新模型配置")
async def update_config(
    config_id: int,
    req: ModelConfigUpdate,
    db: DBSession,
    workspace: WorkspaceDep,
) -> ModelConfigResponse:
    """更新模型配置（组织配置仅 owner 可写）。"""
    return await ModelConfigService(db).update(
        workspace.user_id,
        config_id,
        req,
        org_id=workspace.org_id,
        role=workspace.role,
    )


@router.delete(
    "/{config_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除模型配置",
)
async def delete_config(
    config_id: int,
    db: DBSession,
    workspace: WorkspaceDep,
) -> None:
    """软删除一条模型配置（组织配置仅 owner 可写）。"""
    await ModelConfigService(db).delete(
        workspace.user_id,
        config_id,
        org_id=workspace.org_id,
        role=workspace.role,
    )
