"""认证路由：注册 / 登录 / 当前用户。"""
from fastapi import APIRouter, Depends

from app.runtime.deps import DBSession, get_current_user
from app.service.auth_service import AuthService
from app.types.auth import (
    LoginRequest,
    ProfileUpdate,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=201,
    summary="用户注册（可同时创建组织账号）",
)
async def register(req: RegisterRequest, db: DBSession) -> UserResponse:
    """注册新用户；选择组织账号时同一事务创建组织并成为管理员。"""
    return await AuthService(db).register(req)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="用户登录",
)
async def login(req: LoginRequest, db: DBSession) -> TokenResponse:
    """登录并返回 JWT。"""
    return await AuthService(db).login(req)


@router.get("/me", response_model=UserResponse, summary="当前登录用户")
async def me(user: UserResponse = Depends(get_current_user)) -> UserResponse:
    """返回当前登录用户信息。"""
    return user


@router.put("/me", response_model=UserResponse, summary="修改个人信息")
async def update_me(
    req: ProfileUpdate,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> UserResponse:
    """修改当前用户个人信息（当前支持昵称，后续可扩展头像等）。"""
    return await AuthService(db).update_profile(user.id, req)
