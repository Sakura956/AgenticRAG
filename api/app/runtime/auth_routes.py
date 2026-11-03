"""认证路由：注册 / 登录。"""
from fastapi import APIRouter

from app.runtime.deps import DBSession
from app.service.auth_service import AuthService
from app.types.auth import LoginRequest, RegisterRequest, TokenResponse, UserResponse

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=201,
    summary="用户注册",
)
async def register(req: RegisterRequest, db: DBSession) -> UserResponse:
    """注册新用户。"""
    return await AuthService(db).register(req)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="用户登录",
)
async def login(req: LoginRequest, db: DBSession) -> TokenResponse:
    """登录并返回 JWT。"""
    return await AuthService(db).login(req)