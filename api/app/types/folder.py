"""文件夹相关的请求 / 响应模型。"""
from datetime import datetime

from pydantic import BaseModel, Field


class FolderCreate(BaseModel):
    """创建文件夹请求体。"""

    # 文件夹名称，1~255 字符
    name: str = Field(..., min_length=1, max_length=255, description="文件夹名称")
    # 描述（可空），参与检索上下文注入
    description: str | None = Field(default=None, max_length=2000, description="描述")


class FolderUpdate(BaseModel):
    """更新文件夹请求体（全部字段可选）。"""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    # 描述允许显式置空（传入 null 表示清空）
    description: str | None = Field(default=None, max_length=2000)


class FolderResponse(BaseModel):
    """文件夹响应体。"""

    id: int
    name: str
    description: str | None
    created_at: datetime
    updated_at: datetime