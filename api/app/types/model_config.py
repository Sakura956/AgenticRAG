"""模型配置相关的请求 / 响应模型。

约定：api_key 只在「写入」时允许传入明文，读取时一律返回脱敏后的 api_key_masked。
"""
from datetime import datetime

from pydantic import BaseModel, Field


class ModelConfigBase(BaseModel):
    """模型配置的公共字段与约束。"""

    label: str = Field(..., min_length=1, max_length=255, description="配置标签 / 名称")
    base_url: str = Field(..., min_length=1, max_length=512, description="OpenAI 兼容接口地址")
    model_name: str = Field(..., min_length=1, max_length=255, description="Chat 模型名")
    embedding_model_name: str | None = Field(
        default=None, max_length=255, description="Embedding 模型名（可空）"
    )
    embedding_base_url: str | None = Field(
        default=None, max_length=512, description="Embedding 接口地址（可空，为空复用 base_url）"
    )


class ModelConfigCreate(ModelConfigBase):
    """创建模型配置请求体（api_key 必填）。"""

    api_key: str = Field(..., min_length=1, description="API Key（仅写入时使用）")
    embedding_api_key: str | None = Field(
        default=None, min_length=1, description="Embedding API Key（仅写入时使用，可空复用 api_key）"
    )
    is_default: bool = Field(default=False, description="是否设为默认配置")


class ModelConfigUpdate(BaseModel):
    """更新模型配置请求体（全部字段可选，未传字段保持不变）。"""

    label: str | None = Field(default=None, min_length=1, max_length=255)
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    api_key: str | None = Field(default=None, min_length=1, description="传入则更新，留空则保持原值")
    model_name: str | None = Field(default=None, min_length=1, max_length=255)
    embedding_model_name: str | None = None
    embedding_base_url: str | None = Field(default=None, min_length=1, max_length=512)
    embedding_api_key: str | None = Field(
        default=None, min_length=1, description="传入则更新，传 null 清空（复用 chat 的 key）"
    )
    # 仅允许「设为默认」，不允许直接把某条配置改成非默认（保证始终至少一条默认）
    is_default: bool | None = Field(default=None, description="传 true 表示设为默认")


class ModelConfigResponse(BaseModel):
    """模型配置响应体（api_key 脱敏）。"""

    id: int
    # 归属组织 id：None 表示个人模型配置
    org_id: int | None = None
    label: str
    base_url: str
    api_key_masked: str
    model_name: str
    embedding_model_name: str | None
    embedding_base_url: str | None
    embedding_api_key_masked: str | None
    is_default: bool
    created_at: datetime
    updated_at: datetime