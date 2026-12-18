"""认证相关的请求 / 响应模型。"""
import enum
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, model_validator


class UserRole(str, enum.Enum):
    """平台级角色：普通用户 / 系统超级管理员（与组织内角色无关）。"""

    USER = "user"
    SUPER_ADMIN = "super_admin"


class RegisterRequest(BaseModel):
    """注册请求体。

    password 限制 72 字符以内：bcrypt 对超过 72 字节的输入会静默截断，
    显式限制可以避免用户误以为完整密码生效。

    account_type 为 organization 时，同一事务内创建组织并成为 owner。
    """

    email: EmailStr
    password: str = Field(..., min_length=6, max_length=72)
    # 用户昵称：可选，不填时默认取邮箱 @ 前缀
    nickname: str | None = Field(default=None, max_length=50, description="用户昵称")
    # 注册类型：personal 个人账号 / organization 创建组织账号
    account_type: Literal["personal", "organization"] = Field(
        default="personal", description="注册类型"
    )
    # 组织名称：仅组织账号必填
    org_name: str | None = Field(default=None, max_length=100, description="组织名称")

    @model_validator(mode="after")
    def _validate_org(self) -> "RegisterRequest":
        """整理昵称并校验组织账号必须提供组织名称。"""
        nickname = (self.nickname or "").strip()
        self.nickname = nickname or None
        if self.account_type == "organization":
            name = (self.org_name or "").strip()
            if not name:
                raise ValueError("创建组织账号时必须填写组织名称")
            self.org_name = name
        else:
            self.org_name = None
        return self


class ProfileUpdate(BaseModel):
    """个人信息修改请求体（后续头像等字段可在此扩展）。"""

    nickname: str | None = Field(default=None, max_length=50, description="用户昵称")

    @model_validator(mode="after")
    def _validate_nickname(self) -> "ProfileUpdate":
        """传入昵称时必须为非空字符串（去除首尾空白）。"""
        if self.nickname is not None:
            value = self.nickname.strip()
            if not value:
                raise ValueError("昵称不能为空")
            self.nickname = value
        return self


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
    nickname: str = ""
    # 平台级角色：默认普通用户
    role: UserRole = UserRole.USER
    # 最近一次登录成功时间（存量用户可能为空）
    last_login_at: datetime | None = None
    created_at: datetime
