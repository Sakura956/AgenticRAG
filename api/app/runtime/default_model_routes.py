"""用户端默认模型路由：查看自己使用系统默认模型的额度状态。"""
from fastapi import APIRouter

from app.runtime.deps import CurrentUserDep, DBSession
from app.service.quota_service import QuotaService
from app.types.default_model import DefaultModelStatusResponse

router = APIRouter(prefix="/default-model", tags=["默认模型"])


@router.get(
    "/status",
    response_model=DefaultModelStatusResponse,
    summary="我的默认模型额度状态",
)
async def get_default_model_status(
    db: DBSession,
    user: CurrentUserDep,
) -> DefaultModelStatusResponse:
    """返回全局默认模型是否已配置，以及当前登录用户的已用 / 限额 / 剩余。"""
    return await QuotaService(db).get_status(user.id)
