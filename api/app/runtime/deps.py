"""FastAPI 依赖注入：数据库会话、当前登录用户与工作区上下文。

说明：本模块是 runtime 层唯一的「基础设施接线点」，只负责把数据库会话、当前用户、
可选的组织工作区解析后注入路由函数，不编写数据访问或业务逻辑。
"""
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.database import get_db
from app.service.auth_service import AuthService
from app.service.organization_service import OrganizationService
from app.types.auth import UserResponse, UserRole
from app.types.scope import KnowledgeScope, WorkspaceContext

# Bearer 鉴权方案；auto_error=False 让我们能自定义 401 文案
_bearer_scheme = HTTPBearer(auto_error=False)

# 数据库会话依赖：路由函数用 `db: DBSession` 即可拿到同一个请求内的会话
DBSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)
    ],
    db: DBSession,
) -> UserResponse:
    """解析 Authorization: Bearer <token>，返回当前登录用户。"""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="未提供认证信息"
        )
    return await AuthService(db).get_current_user(credentials.credentials)


async def get_current_admin(
    user: Annotated[UserResponse, Depends(get_current_user)],
) -> UserResponse:
    """仅允许系统管理员访问；角色每次请求实时查库，降级后立即失效。"""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="需要系统管理员权限",
        )
    return user


# 系统管理员依赖：管理后台路由用 `admin: AdminDep`
AdminDep = Annotated[UserResponse, Depends(get_current_admin)]

# 当前登录用户依赖：用户端路由用 `user: CurrentUserDep`
CurrentUserDep = Annotated[UserResponse, Depends(get_current_user)]


async def get_workspace_context(
    db: DBSession,
    user: Annotated[UserResponse, Depends(get_current_user)],
    x_org_id: Annotated[str | None, Header(alias="X-Org-Id")] = None,
) -> WorkspaceContext:
    """解析当前工作区：未带 / 空 X-Org-Id 为个人空间，否则实时校验组织成员身份。"""
    raw = (x_org_id or "").strip()
    if not raw:
        return WorkspaceContext(
            user_id=user.id, scope=KnowledgeScope.personal(user.id), role=None
        )
    try:
        org_id = int(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="X-Org-Id 不合法"
        ) from exc
    # 校验组织存在且当前用户是 active 成员（被移除后立即失效）
    _, membership = await OrganizationService(db).require_member(org_id, user.id)
    return WorkspaceContext(
        user_id=user.id,
        scope=KnowledgeScope.organization(org_id),
        role=membership.role,
    )


# 工作区上下文依赖：知识库 / 模型配置路由用 `workspace: WorkspaceDep`
WorkspaceDep = Annotated[WorkspaceContext, Depends(get_workspace_context)]
