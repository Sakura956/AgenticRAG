"""认证业务逻辑：注册、登录、获取当前用户。"""
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.user_repo import UserRepo
from app.service.organization_service import OrganizationService
from app.service.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.types.auth import (
    LoginRequest,
    ProfileUpdate,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)


def _display_nickname(email: str, nickname: str | None) -> str:
    """昵称展示兜底：为空时取邮箱 @ 前缀。"""
    value = (nickname or "").strip()
    if value:
        return value
    return email.split("@", 1)[0][:50]


class AuthService:
    """认证相关的业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.user_repo = UserRepo(db)

    async def register(self, req: RegisterRequest) -> UserResponse:
        """注册新用户；组织账号在同一事务内创建组织并成为 owner。"""
        existing = await self.user_repo.get_by_email(req.email)
        if existing is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该邮箱已被注册")

        try:
            nickname = req.nickname or req.email.split("@", 1)[0][:50]
            user = await self.user_repo.create(
                req.email, hash_password(req.password), nickname
            )
            if req.account_type == "organization" and req.org_name:
                # 复用组织创建逻辑，与 POST /orgs 保持一致
                await OrganizationService(self.db).create_org_in_session(
                    user.id, req.org_name
                )
            await self.db.commit()
        except Exception:
            # 组织创建失败时回滚用户，避免出现半成品账号
            await self.db.rollback()
            raise
        await self.db.refresh(user)
        return UserResponse(
            id=user.id,
            email=user.email,
            nickname=_display_nickname(user.email, user.nickname),
            role=user.role,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )

    async def login(self, req: LoginRequest) -> TokenResponse:
        """登录：校验邮箱密码后签发 JWT，并记录最近登录时间。"""
        user = await self.user_repo.get_by_email(req.email)
        if user is None or not verify_password(req.password, user.password_hash):
            # 统一错误信息，避免暴露「邮箱是否存在」的枚举线索
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="邮箱或密码错误"
            )

        # 登录成功才更新最近登录时间，失败登录不记录
        await self.user_repo.update_last_login(user.id)
        await self.db.commit()

        token = create_access_token(user.id)
        return TokenResponse(access_token=token, token_type="bearer")

    async def update_profile(
        self, user_id: int, req: ProfileUpdate
    ) -> UserResponse:
        """修改当前用户个人信息（目前支持昵称，后续可扩展头像等字段）。"""
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在"
            )
        if req.nickname is not None:
            user.nickname = req.nickname
        await self.db.commit()
        await self.db.refresh(user)
        return UserResponse(
            id=user.id,
            email=user.email,
            nickname=_display_nickname(user.email, user.nickname),
            role=user.role,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )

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

        return UserResponse(
            id=user.id,
            email=user.email,
            nickname=_display_nickname(user.email, user.nickname),
            role=user.role,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )
