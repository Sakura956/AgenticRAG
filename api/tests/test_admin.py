"""系统管理后台核心逻辑单元测试（不依赖数据库 / Redis）。"""
import asyncio
from datetime import datetime

import pytest
from fastapi import HTTPException

from app.repo.repositories.admin_repo import escape_like
from app.runtime.deps import get_current_admin
from app.types.auth import RegisterRequest, UserResponse, UserRole


def _make_user(role: UserRole) -> UserResponse:
    """构造指定角色的用户响应对象。"""
    return UserResponse(
        id=1,
        email="a@example.com",
        nickname="a",
        role=role,
        created_at=datetime.utcnow(),
    )


def test_escape_like_escapes_wildcards() -> None:
    """LIKE 关键词中的 % / _ / 反斜杠会被转义。"""
    assert escape_like("a%b_c\\d") == "a\\%b\\_c\\\\d"
    assert escape_like("normal") == "normal"


def test_get_current_admin_allows_super_admin() -> None:
    """系统管理员可以通过管理员依赖校验。"""
    user = _make_user(UserRole.SUPER_ADMIN)
    assert asyncio.run(get_current_admin(user)) == user


def test_get_current_admin_rejects_normal_user() -> None:
    """普通用户访问管理员依赖返回 403。"""
    user = _make_user(UserRole.USER)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(get_current_admin(user))
    assert exc.value.status_code == 403
    assert exc.value.detail == "需要系统管理员权限"


def test_register_request_ignores_role_field() -> None:
    """注册请求不能通过传入 role 字段提权。"""
    req = RegisterRequest(
        email="x@example.com", password="secret123", role="super_admin"
    )
    assert not hasattr(req, "role")


def test_user_response_default_role_is_user() -> None:
    """用户响应默认角色为普通用户，最近登录时间默认为空。"""
    user = UserResponse(id=1, email="a@example.com", created_at=datetime.utcnow())
    assert user.role == UserRole.USER
    assert user.last_login_at is None
