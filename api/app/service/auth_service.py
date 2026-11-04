"""认证业务逻辑：注册、登录、获取当前用户。"""
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.user_repo import UserRepo
from app.service.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.types.auth import LoginRequest, RegisterRequest, TokenResponse, UserResponse


class AuthService:
    """认证相关的业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.user_repo = UserRepo(db)

    async def register(self, req: RegisterRequest) -> UserResponse:
        """注册新用户：校验邮箱唯一后写入。"""
        existing = await self.user_repo.get_by_email(req.email)
        if existing is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该邮箱已被注册")

        user = await self.user_repo.create(req.email, hash_password(req.password))
        await self.db.commit()
        await self.db.refresh(user)
        return UserResponse(id=user.id, email=user.email, created_at=user.created_at)

    async def login(self, req: LoginRequest) -> TokenResponse:
        """登录：校验邮箱密码后签发 JWT。"""
        user = await self.user_repo.get_by_email(req.email)
        if user is None or not verify_password(req.password, user.password_hash):
            # 统一错误信息，避免暴露「邮箱是否存在」的枚举线索
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="邮箱或密码错误"
            )

        token = create_access_token(user.id)
        return TokenResponse(access_token=token, token_type="bearer")

    async def get_current_user(self, token: str) -> UserResponse:
        """根据 JWT 解析并返回当前用户，供鉴权依赖调用。"""
        user_id = decode_access_token(token)
        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="无效或过期的 Token"
            )

        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在"
            )

        return UserResponse(id=user.id, email=user.email, created_at=user.created_at)