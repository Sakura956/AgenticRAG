"""全局默认模型与用量配额相关的请求 / 响应模型。

约定：
- 管理端读取全局默认模型时 api_key 只返回脱敏值 api_key_masked；
- 用户端接口不返回 base_url / api_key，只返回模型名与额度余量；
- 额度三个维度取值：NULL = 不限制，0 = 禁止，正整数 = 限额。
"""
import enum
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.types.auth import UserRole


class ModelSource(str, enum.Enum):
    """本轮对话实际使用的模型来源。"""

    PERSONAL = "personal"
    ORG = "org"
    SYSTEM_DEFAULT = "system_default"


@dataclass
class ResolvedChatModel:
    """模型解析结果：客户端 + 来源 + 模型名（service 内部使用）。"""

    client: Any
    source: ModelSource
    model_name: str


# ---- 管理端：全局默认模型 ------------------------------------------------


class AdminDefaultModelUpdate(BaseModel):
    """新增 / 更新全局默认大模型配置请求体。"""

    base_url: str = Field(..., min_length=1, max_length=512, description="OpenAI 兼容接口地址")
    model_name: str = Field(..., min_length=1, max_length=255, description="Chat 模型名")
    # 首次配置必填；已配置时留空表示保持原值
    api_key: str | None = Field(default=None, max_length=1024, description="API Key，更新时留空保持原值")

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        """去空白并校验必须是 http(s) 地址。"""
        raw = value.strip()
        if not raw:
            raise ValueError("接口地址不能为空")
        if not (raw.startswith("http://") or raw.startswith("https://")):
            raise ValueError("接口地址必须以 http:// 或 https:// 开头")
        if raw in ("http://", "https://"):
            raise ValueError("接口地址不合法")
        return raw

    @field_validator("model_name")
    @classmethod
    def _validate_model_name(cls, value: str) -> str:
        """模型名去空白后必须非空。"""
        raw = value.strip()
        if not raw:
            raise ValueError("模型名不能为空")
        return raw

    @field_validator("api_key")
    @classmethod
    def _normalize_api_key(cls, value: str | None) -> str | None:
        """空白字符串统一按未填写处理。"""
        if value is None:
            return None
        raw = value.strip()
        return raw or None


class AdminDefaultModelResponse(BaseModel):
    """全局默认大模型配置响应（api_key 脱敏）。"""

    configured: bool
    base_url: str | None = None
    model_name: str | None = None
    api_key_masked: str | None = None
    updated_by: int | None = None
    updated_by_email: str | None = None
    updated_at: datetime | None = None


# ---- 管理端 / 用户端：额度模型 -------------------------------------------


class QuotaLimits(BaseModel):
    """三个维度的额度限制快照（NULL 表示不限制）。"""

    daily_limit_tokens: int | None = None
    monthly_limit_tokens: int | None = None
    total_limit_tokens: int | None = None


class QuotaPolicyPayload(QuotaLimits):
    """全局默认额度策略更新请求体（全量覆盖，三项均需提交）。"""

    daily_limit_tokens: int | None = Field(..., ge=0, description="每日限额，null 表示不限制")
    monthly_limit_tokens: int | None = Field(..., ge=0, description="每月限额，null 表示不限制")
    total_limit_tokens: int | None = Field(..., ge=0, description="通用总额度，null 表示不限制")


class AdminUserQuotaUpdate(QuotaPolicyPayload):
    """用户自定义额度更新请求体（整行覆盖，三项均需提交）。"""


class QuotaPolicyResponse(QuotaLimits):
    """全局默认额度策略响应。"""

    updated_by: int | None = None
    updated_at: datetime | None = None


class QuotaUsageSummary(BaseModel):
    """用户三个维度的已用量摘要。"""

    daily_used_tokens: int
    monthly_used_tokens: int
    total_used_tokens: int


class QuotaRemaining(BaseModel):
    """用户三个维度的剩余额度（限额为 null 时剩余也为 null）。"""

    daily_remaining_tokens: int | None
    monthly_remaining_tokens: int | None
    total_remaining_tokens: int | None


class AdminUserQuotaItem(BaseModel):
    """管理端用户额度列表条目 / 单用户额度详情。"""

    user_id: int
    email: str
    nickname: str
    role: UserRole
    # inherit 跟随全局 / custom 自定义
    quota_mode: Literal["inherit", "custom"]
    custom: QuotaLimits | None = None
    effective: QuotaLimits
    usage: QuotaUsageSummary
    remaining: QuotaRemaining
    blocked: bool


class AdminQuotaAdjustResult(BaseModel):
    """赠送 / 充值 / 清零 / 回滚后的响应：最新额度详情 + 本次调整流水 id。"""

    quota: AdminUserQuotaItem
    adjustment_id: int


class QuotaAdjustRequest(BaseModel):
    """赠送 / 充值通用余量请求体。"""

    tokens: int = Field(..., gt=0, le=10**12, description="增加的通用余量 token 数")
    remark: str | None = Field(default=None, max_length=255, description="备注")

    @field_validator("remark")
    @classmethod
    def _normalize_remark(cls, value: str | None) -> str | None:
        """备注去空白，空串按 None 处理。"""
        if value is None:
            return None
        raw = value.strip()
        return raw or None


class ResetUsageRequest(BaseModel):
    """清零已用量请求体。"""

    scope: Literal["daily", "monthly", "total", "all"] = Field(..., description="清零范围")
    remark: str | None = Field(default=None, max_length=255, description="备注")

    @field_validator("remark")
    @classmethod
    def _normalize_remark(cls, value: str | None) -> str | None:
        """备注去空白，空串按 None 处理。"""
        if value is None:
            return None
        raw = value.strip()
        return raw or None


class RollbackUsageRequest(BaseModel):
    """回滚用量请求体。"""

    remark: str | None = Field(default=None, max_length=255, description="备注")

    @field_validator("remark")
    @classmethod
    def _normalize_remark(cls, value: str | None) -> str | None:
        """备注去空白，空串按 None 处理。"""
        if value is None:
            return None
        raw = value.strip()
        return raw or None


class AdminUsageLogItem(BaseModel):
    """管理端默认模型用量流水条目。"""

    id: int
    model_name: str | None = None
    conversation_id: int | None = None
    request_mode: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    is_estimated: bool
    stat_date: date
    stat_month: str
    is_rolled_back: bool
    rolled_back_at: datetime | None = None
    created_at: datetime


class AdminAdjustmentItem(BaseModel):
    """管理端额度调整流水条目。"""

    id: int
    user_id: int
    operator_id: int
    operator_email: str | None = None
    action: str
    tokens: int
    target_usage_log_id: int | None = None
    scope: str | None = None
    remark: str | None = None
    detail: dict | None = None
    created_at: datetime


# ---- 用户端：默认模型状态 ------------------------------------------------


class QuotaDimensionStatus(BaseModel):
    """单个维度的额度状态（已用 / 限额 / 剩余 / 下次重置时间）。"""

    limit: int | None
    used: int
    remaining: int | None
    reset_at: datetime | None


class DefaultModelStatusResponse(BaseModel):
    """当前登录用户使用系统默认模型的额度状态。"""

    configured: bool
    model_name: str | None = None
    using_default: bool
    exempt: bool
    daily: QuotaDimensionStatus
    monthly: QuotaDimensionStatus
    total: QuotaDimensionStatus
    blocked: bool
    blocked_reason: str | None = None
