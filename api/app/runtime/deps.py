"""FastAPI 依赖注入：数据库会话与当前登录用户。

说明：本模块是 runtime 层唯一的「基础设施接线点」——
它只负责把数据库会话、当前用户注入到路由函数，不编写任何数据访问或业务逻辑
（那些统一在 repo/ 与 service/ 层）。为保持分层清晰，路由层不直接 import repo/
或 sqlalchemy，而是通过本模块提供的 DBSession 依赖注入数据库会话。
"""
#Python3.9+，FastAPI 推荐写法，给类型附加`Depends`依赖信息；
from typing import Annotated

from fastapi import Depends, HTTPException, status
#FastAPI 内置 Bearer Token 鉴权工具，解析请求头
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
#SQLAlchemy 异步数据库会话类型
from sqlalchemy.ext.asyncio import AsyncSession
#来自repo/db/database.py，生成每个请求独立的数据库会话
from app.repo.db.database import get_db
from app.service.auth_service import AuthService
from app.types.auth import UserResponse

# Bearer 鉴权方案；auto_error=False 让我们能自定义 401 文案
_bearer_scheme = HTTPBearer(auto_error=False)

# 数据库会话依赖：路由函数用 `db: DBSession` 即可拿到同一个请求内的会话
#Annotated[真实类型, Depends(依赖函数)]:真实类型：AsyncSession（sqlalchemy 异步会话）,`Depends(get_db)`：每个 HTTP 请求调用`get_db()`拿到会话，注入到参数
DBSession = Annotated[AsyncSession, Depends(get_db)]

#获取当前登录用户（鉴权依赖）
async def get_current_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)
    ],
    db: DBSession,
) -> UserResponse:
    """解析 Authorization: Bearer <token>，返回当前登录用户。

    未携带凭据 / 凭据无效时统一返回 401。
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="未提供认证信息"
        )
    return await AuthService(db).get_current_user(credentials.credentials)