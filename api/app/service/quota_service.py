"""默认模型额度计算、校验、计量与用户端状态查询。

核心规则（详见 docs/06-全局默认模型与用量配额设计.md）：
- 生效额度：用户自定义行整行覆盖全局策略；无自定义行时继承全局策略；全局策略缺失按三项 0 兜底。
- 三个维度同时生效：NULL = 不限制，0 = 禁止，正整数 = 限额。
- 时区固定取配置 QUOTA_TIMEZONE（默认 Asia/Shanghai）切分自然日 / 自然月。
- 只有实际使用系统全局默认模型时才校验额度并记录用量；super_admin 豁免。
"""
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.repo.clients.llm_client import content_to_text
from app.repo.db.models import ModelUsageLog, SystemDefaultModel, UserQuotaUsage
from app.repo.repositories.model_config_repo import ModelConfigRepo
from app.repo.repositories.quota_repo import QuotaRepo
from app.repo.repositories.system_default_model_repo import SystemDefaultModelRepo
from app.repo.repositories.user_repo import UserRepo
from app.types.auth import UserRole
from app.types.chat import QuotaSnapshot
from app.types.default_model import (
    DefaultModelStatusResponse,
    ModelSource,
    QuotaDimensionStatus,
)

# 全局策略缺失时的兜底值：三项均为 0（默认禁止普通用户使用系统默认模型）
DEFAULT_LIMITS: tuple[int | None, int | None, int | None] = (0, 0, 0)


# ---- 时区与统计周期 ------------------------------------------------------


def get_quota_tz():
    """返回配额统计使用的时区对象；Windows 缺少时区库时对 Asia/Shanghai 兜底 UTC+8。"""
    name = get_settings().QUOTA_TIMEZONE or "Asia/Shanghai"
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - 缺少 tzdata 时使用固定偏移兜底
        if name in ("Asia/Shanghai", "Asia/Chongqing", "PRC"):
            return timezone(timedelta(hours=8), name="Asia/Shanghai")
        return timezone.utc


def to_quota_tz(value: datetime) -> datetime:
    """把时间转换到配额时区；无 tzinfo 的 naive 时间按配额时区理解。"""
    tz = get_quota_tz()
    if value.tzinfo is None:
        return value.replace(tzinfo=tz)
    return value.astimezone(tz)


def now_local(now: datetime | None = None) -> datetime:
    """返回配额时区下的当前时间（或转换传入的时间）。"""
    if now is None:
        return datetime.now(get_quota_tz())
    return to_quota_tz(now)


def stat_date_and_month(now: datetime | None = None) -> tuple[date, str]:
    """计算某时刻在配额时区下的统计日期（date）与统计月份（YYYY-MM）。"""
    local = now_local(now)
    return local.date(), local.strftime("%Y-%m")


def daily_reset_at(now: datetime | None = None) -> datetime:
    """每日额度的下次重置时间：次日 00:00:00（配额时区）。"""
    local = now_local(now)
    next_day = local.date() + timedelta(days=1)
    return datetime.combine(next_day, time.min, tzinfo=local.tzinfo)


def monthly_reset_at(now: datetime | None = None) -> datetime:
    """每月额度的下次重置时间：下月 1 日 00:00:00（配额时区）。"""
    local = now_local(now)
    year, month = local.year, local.month
    if month == 12:
        year, month = year + 1, 1
    else:
        month += 1
    return datetime(year, month, 1, 0, 0, 0, tzinfo=local.tzinfo)


# ---- token 估算与用量采集 ------------------------------------------------


def _is_cjk_char(ch: str) -> bool:
    """判断字符是否属于中日韩字符（汉字 / 假名 / 韩文）。"""
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0x3040 <= code <= 0x30FF
        or 0xAC00 <= code <= 0xD7AF
        or 0x20000 <= code <= 0x2FA1F
    )


def estimate_tokens(text: str | None) -> int:
    """provider 未返回 usage 时的兜底估算：CJK 字符按 1 token，其余按 1/4 token，向上取整。"""
    if not text:
        return 0
    cjk_count = sum(1 for ch in text if _is_cjk_char(ch))
    non_cjk_count = len(text) - cjk_count
    return math.ceil(cjk_count + non_cjk_count / 4)


def messages_text(messages: list[Any]) -> str:
    """把 LangChain 消息列表（或 dict / 字符串）拼成纯文本，用于估算输入 token。"""
    parts: list[str] = []
    for message in messages:
        if isinstance(message, dict):
            content = message.get("content")
        else:
            content = getattr(message, "content", message)
        if content is None:
            continue
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, str):
                    parts.append(block)
                elif isinstance(block, dict):
                    parts.append(str(block.get("text") or ""))
        else:
            parts.append(content_to_text(content))
    return "\n".join(parts)


@dataclass
class UsageCollector:
    """单轮对话的 token 用量采集器：汇总本轮所有发往系统默认模型的调用。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    is_estimated: bool = False
    calls: int = 0

    def add(
        self,
        usage: dict | None = None,
        prompt_text: str = "",
        completion_text: str = "",
    ) -> None:
        """记录一次调用：有 usage 用真实值，没有则按文本估算并标记 is_estimated。"""
        self.calls += 1
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        total_tokens: int | None = None

        if isinstance(usage, dict):
            raw_prompt = usage.get("prompt_tokens")
            raw_completion = usage.get("completion_tokens")
            raw_total = usage.get("total_tokens")
            if raw_prompt is not None or raw_completion is not None or raw_total is not None:
                prompt_tokens = max(0, int(raw_prompt or 0))
                completion_tokens = max(0, int(raw_completion or 0))
                if raw_total is not None:
                    total_tokens = max(0, int(raw_total))
                else:
                    total_tokens = prompt_tokens + completion_tokens

        if prompt_tokens is None or completion_tokens is None or total_tokens is None:
            prompt_tokens = estimate_tokens(prompt_text)
            completion_tokens = estimate_tokens(completion_text)
            total_tokens = prompt_tokens + completion_tokens
            self.is_estimated = True

        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.total_tokens += total_tokens

    def to_dict(self) -> dict[str, int | bool]:
        """导出汇总结果，便于测试断言或组装响应。"""
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "is_estimated": self.is_estimated,
        }


@dataclass
class QuotaUsageInfo:
    """某用户三个维度的已用量（已完成周期折算）。"""

    daily: int
    monthly: int
    total: int


# ---- 额度计算纯函数 ------------------------------------------------------


def calc_remaining(limit: int | None, used: int) -> int | None:
    """计算剩余额度：NULL 表示不限制返回 None；否则 MAX(0, limit - used)。"""
    if limit is None:
        return None
    return max(0, int(limit) - int(used))


def quota_blocked_reason(
    daily_limit: int | None,
    monthly_limit: int | None,
    total_limit: int | None,
    used_daily: int,
    used_monthly: int,
    used_total: int,
) -> str | None:
    """返回第一个耗尽维度的提示文案（优先级：每日 → 每月 → 通用）；均未耗尽返回 None。"""
    if daily_limit is not None and used_daily >= daily_limit:
        return (
            f"今日默认模型额度已用完（每日限额 {daily_limit} tokens），明日 00:00 重置；"
            "也可在「模型配置」中配置自己的模型继续对话"
        )
    if monthly_limit is not None and used_monthly >= monthly_limit:
        return (
            f"本月默认模型额度已用完（每月限额 {monthly_limit} tokens），下月 1 日重置；"
            "也可在「模型配置」中配置自己的模型继续对话"
        )
    if total_limit is not None and used_total >= total_limit:
        return (
            f"默认模型通用额度已用完（总额度 {total_limit} tokens），"
            "可在「模型配置」中配置自己的模型继续对话"
        )
    return None


def limits_from_system_policy(
    policy: Any | None,
) -> tuple[int | None, int | None, int | None]:
    """把全局策略 ORM 对象转成三元组；行缺失时按三项 0 兜底。"""
    if policy is None:
        return DEFAULT_LIMITS
    return (
        policy.daily_limit_tokens,
        policy.monthly_limit_tokens,
        policy.total_limit_tokens,
    )


def system_model_is_configured(config: SystemDefaultModel | None) -> bool:
    """全局默认模型是否已完整配置（base_url / api_key / model_name 都非空）。"""
    return bool(
        config is not None
        and config.base_url
        and config.api_key_encrypted
        and config.model_name
    )


def usage_from_row(
    row: UserQuotaUsage | None,
    today: date,
    month: str,
) -> QuotaUsageInfo:
    """根据周期折算已用量：日 / 月周期过期按 0 计算，累计用量始终有效。"""
    if row is None:
        return QuotaUsageInfo(daily=0, monthly=0, total=0)
    daily = row.daily_used_tokens if row.daily_period == today else 0
    monthly = row.monthly_used_tokens if row.monthly_period == month else 0
    return QuotaUsageInfo(
        daily=int(daily or 0),
        monthly=int(monthly or 0),
        total=int(row.total_used_tokens or 0),
    )


class QuotaService:
    """默认模型额度校验、记账与用户端状态查询。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = QuotaRepo(db)
        self.model_config_repo = ModelConfigRepo(db)
        self.system_model_repo = SystemDefaultModelRepo(db)
        self.user_repo = UserRepo(db)

    # ---- 生效额度与已用量 ------------------------------------------------

    async def get_effective_limits(
        self, user_id: int
    ) -> tuple[int | None, int | None, int | None]:
        """生效额度：用户自定义行整行覆盖全局策略；否则继承全局策略；缺失按 (0, 0, 0)。"""
        user_policy = await self.repo.get_user_policy(user_id)
        if user_policy is not None:
            return (
                user_policy.daily_limit_tokens,
                user_policy.monthly_limit_tokens,
                user_policy.total_limit_tokens,
            )
        system_policy = await self.repo.get_system_policy()
        return limits_from_system_policy(system_policy)

    async def get_usage(
        self, user_id: int, now: datetime | None = None
    ) -> QuotaUsageInfo:
        """读取用户已用量（按当前日 / 月周期折算，不写库）。"""
        today, month = stat_date_and_month(now)
        row = await self.repo.get_usage(user_id)
        return usage_from_row(row, today, month)

    # ---- 额度校验与快照 --------------------------------------------------

    async def ensure_allowed(
        self,
        user_id: int,
        is_admin: bool = False,
        model_source: ModelSource | str | None = None,
        now: datetime | None = None,
    ) -> QuotaSnapshot | None:
        """对话前预检：仅系统默认模型且非管理员时校验；耗尽抛 429。"""
        if model_source is not None:
            source_value = (
                model_source.value
                if isinstance(model_source, ModelSource)
                else str(model_source)
            )
            if source_value != ModelSource.SYSTEM_DEFAULT.value:
                return None
        if is_admin:
            return None

        daily_limit, monthly_limit, total_limit = await self.get_effective_limits(user_id)
        usage = await self.get_usage(user_id, now=now)
        reason = quota_blocked_reason(
            daily_limit,
            monthly_limit,
            total_limit,
            usage.daily,
            usage.monthly,
            usage.total,
        )
        if reason:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=reason)
        return self._build_snapshot(
            daily_limit, monthly_limit, total_limit, usage
        )

    @staticmethod
    def _build_snapshot(
        daily_limit: int | None,
        monthly_limit: int | None,
        total_limit: int | None,
        usage: QuotaUsageInfo,
    ) -> QuotaSnapshot:
        """由生效额度与已用量构造剩余额度摘要。"""
        reason = quota_blocked_reason(
            daily_limit,
            monthly_limit,
            total_limit,
            usage.daily,
            usage.monthly,
            usage.total,
        )
        return QuotaSnapshot(
            daily_remaining=calc_remaining(daily_limit, usage.daily),
            monthly_remaining=calc_remaining(monthly_limit, usage.monthly),
            total_remaining=calc_remaining(total_limit, usage.total),
            blocked=reason is not None,
        )

    async def snapshot(self, user_id: int) -> QuotaSnapshot:
        """返回当前用户剩余额度摘要（供对话响应 / SSE done 使用）。"""
        daily_limit, monthly_limit, total_limit = await self.get_effective_limits(user_id)
        usage = await self.get_usage(user_id)
        return self._build_snapshot(daily_limit, monthly_limit, total_limit, usage)

    # ---- 记账 ------------------------------------------------------------

    async def record_usage(
        self,
        user_id: int,
        usage: UsageCollector | dict,
        conversation_id: int | None = None,
        mode: str = "sync",
        model_name: str | None = None,
        model_source: str = "system_default",
        now: datetime | None = None,
    ) -> ModelUsageLog:
        """写入一轮用量流水并累加三项计数器（只 flush，不 commit）。"""
        if isinstance(usage, UsageCollector):
            prompt_tokens = usage.prompt_tokens
            completion_tokens = usage.completion_tokens
            total_tokens = usage.total_tokens
            is_estimated = usage.is_estimated
        else:
            prompt_tokens = max(0, int(usage.get("prompt_tokens") or 0))
            completion_tokens = max(0, int(usage.get("completion_tokens") or 0))
            raw_total = usage.get("total_tokens")
            total_tokens = (
                max(0, int(raw_total))
                if raw_total is not None
                else prompt_tokens + completion_tokens
            )
            is_estimated = bool(usage.get("is_estimated", False))

        stat_date, stat_month = stat_date_and_month(now)
        log = ModelUsageLog(
            user_id=user_id,
            model_source=model_source,
            model_name=model_name,
            conversation_id=conversation_id,
            request_mode=mode,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            is_estimated=is_estimated,
            stat_date=stat_date,
            stat_month=stat_month,
            is_rolled_back=False,
        )
        await self.repo.add_usage_log(log)
        await self.repo.add_usage(user_id, total_tokens, stat_date, stat_month)
        return log

    # ---- 用户端状态 ------------------------------------------------------

    async def _has_personal_default(self, user_id: int) -> bool:
        """用户是否存在完整可用的个人默认模型配置。"""
        config = await self.model_config_repo.get_default(user_id)
        return bool(
            config is not None
            and config.base_url
            and config.api_key_encrypted
            and config.model_name
        )

    async def get_status(
        self, user_id: int, now: datetime | None = None
    ) -> DefaultModelStatusResponse:
        """当前登录用户使用系统默认模型的额度状态（仅本人）。"""
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")

        exempt = user.role == UserRole.SUPER_ADMIN.value
        system_config = await self.system_model_repo.get()
        configured = system_model_is_configured(system_config)
        has_personal_default = await self._has_personal_default(user_id)

        daily_limit, monthly_limit, total_limit = await self.get_effective_limits(user_id)
        usage = await self.get_usage(user_id, now=now)
        reason = None
        if not exempt:
            reason = quota_blocked_reason(
                daily_limit,
                monthly_limit,
                total_limit,
                usage.daily,
                usage.monthly,
                usage.total,
            )

        return DefaultModelStatusResponse(
            configured=configured,
            model_name=system_config.model_name if configured and system_config else None,
            using_default=not has_personal_default,
            exempt=exempt,
            daily=QuotaDimensionStatus(
                limit=daily_limit,
                used=usage.daily,
                remaining=calc_remaining(daily_limit, usage.daily),
                reset_at=daily_reset_at(now),
            ),
            monthly=QuotaDimensionStatus(
                limit=monthly_limit,
                used=usage.monthly,
                remaining=calc_remaining(monthly_limit, usage.monthly),
                reset_at=monthly_reset_at(now),
            ),
            total=QuotaDimensionStatus(
                limit=total_limit,
                used=usage.total,
                remaining=calc_remaining(total_limit, usage.total),
                reset_at=None,
            ),
            blocked=reason is not None,
            blocked_reason=reason,
        )
