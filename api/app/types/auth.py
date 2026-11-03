"""认证相关的请求 / 响应模型。"""
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    """注册请求体。

    password 限制 72 字符以内：bcrypt 对超过 72 字节的输入会静默截断，
    显式限制可以避免用户误以为完整密码生效。
    """

    email: EmailStr
    password: str = Field(..., min_length=6, max_length=72)


class LoginRequest(BaseModel):
    """登录请求体。"""

    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    """登录成功返回的 JWT。"""

    access_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    """对外暴露的用户信息（绝不包含密码哈希）。"""

    id: int
    email: str
    created_at: datetime