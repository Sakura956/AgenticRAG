"""全局默认模型与用户额度管理端业务逻辑。

包含：
- 全局默认大模型配置（读取脱敏 / 保存 / 清空）
- 全局默认额度策略（读取 / 全量覆盖）
- 用户额度列表 / 自定义额度 / 恢复跟随全局
- 通用余量赠送 / 充值、已用量清零、单条用量流水回滚
- 用量流水 / 调整流水查询

所有写操作与调整流水在同一事务内提交。
"""
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.crypto import decrypt_secret, encrypt_secret
from app.repo.db.models import (
    ModelUsageLog,
    QuotaAdjustmentLog,
    User,
    UserQuotaPolicy,
    UserQuotaUsage,
)
from app.repo.repositories.quota_repo import QuotaRepo
from app.repo.repositories.system_default_model_repo import SystemDefaultModelRepo
from app.repo.repositories.user_repo import UserRepo
from app.service.quota_service import (
    calc_remaining,
    limits_from_system_policy,
    quota_blocked_reason,
    stat_date_and_month,
    usage_from_row,
)
from app.types.admin import PageResponse
from app.types.auth import UserRole
from app.types.default_model import (
    AdminAdjustmentItem,
    AdminDefaultModelResponse,
    AdminDefaultModelUpdate,
    AdminQuotaAdjustResult,
    AdminUsageLogItem,
    AdminUserQuotaItem,
    AdminUserQuotaUpdate,
    QuotaLimits,
    QuotaPolicyPayload,
    QuotaPolicyResponse,
    QuotaRemaining,
    QuotaUsageSummary,
)


def mask_secret(api_key_encrypted: str) -> str:
    """把加密的 API Key 脱敏为「****末四位」。"""
    plain = decrypt_secret(api_key_encrypted)
    if len(plain) <= 4:
        return "****"
    return f"****{plain[-4:]}"


class DefaultModelAdminService:
    """管理后台「默认模型与额度」页的业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.model_repo = SystemDefaultModelRepo(db)
        self.quota_repo = QuotaRepo(db)
        self.user_repo = UserRepo(db)

    # ---- 全局默认大模型 --------------------------------------------------

    async def _to_model_response(self, row) -> AdminDefaultModelResponse:
        """把单行配置转成脱敏响应（附带最后修改人邮箱）。"""
        if row is None:
            return AdminDefaultModelResponse(configured=False)
        updater = (
            await self.user_repo.get_by_id(row.updated_by) if row.updated_by else None
        )
        return AdminDefaultModelResponse(
            configured=True,
            base_url=row.base_url,
            model_name=row.model_name,
            api_key_masked=mask_secret(row.api_key_encrypted),
            updated_by=row.updated_by,
            updated_by_email=updater.email if updater else None,
            updated_at=row.updated_at,
        )

    async def get_default_model(self) -> AdminDefaultModelResponse:
        """查看全局默认模型配置（api_key 仅脱敏）。"""
        return await self._to_model_response(await self.model_repo.get())

    async def set_default_model(
        self, admin_id: int, req: AdminDefaultModelUpdate
    ) -> AdminDefaultModelResponse:
        """新增 / 更新全局默认模型：首次必须填 api_key，更新留空保持原值。"""
        existing = await self.model_repo.get()
        api_key = (req.api_key or "").strip()
        if existing is None:
            if not api_key:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="首次配置全局默认模型必须填写 API Key",
                )
            encrypted = encrypt_secret(api_key)
        else:
            encrypted = (
                encrypt_secret(api_key) if api_key else existing.api_key_encrypted
            )

        row = await self.model_repo.upsert(
            base_url=req.base_url,
            model_name=req.model_name,
            api_key_encrypted=encrypted,
            updated_by=admin_id,
        )
        await self.db.commit()
        await self.db.refresh(row)
        return await self._to_model_response(row)

    async def clear_default_model(self) -> None:
        """清空全局默认模型配置（幂等）。"""
        await self.model_repo.delete()
        await self.db.commit()

    # ---- 全局默认额度策略 ------------------------------------------------

    async def get_quota_policy(self) -> QuotaPolicyResponse:
        """读取全局默认额度策略；行缺失时按三项 0 兜底。"""
        policy = await self.quota_repo.get_system_policy()
        if policy is None:
            return QuotaPolicyResponse(
                daily_limit_tokens=0,
                monthly_limit_tokens=0,
                total_limit_tokens=0,
                updated_by=None,
                updated_at=None,
            )
        return QuotaPolicyResponse(
            daily_limit_tokens=policy.daily_limit_tokens,
            monthly_limit_tokens=policy.monthly_limit_tokens,
            total_limit_tokens=policy.total_limit_tokens,
            updated_by=policy.updated_by,
            updated_at=policy.updated_at,
        )

    async def set_quota_policy(
        self, admin_id: int, payload: QuotaPolicyPayload
    ) -> QuotaPolicyResponse:
        """全量覆盖全局默认额度策略。"""
        policy = await self.quota_repo.upsert_system_policy(
            daily_limit_tokens=payload.daily_limit_tokens,
            monthly_limit_tokens=payload.monthly_limit_tokens,
            total_limit_tokens=payload.total_limit_tokens,
            updated_by=admin_id,
        )
        await self.db.commit()
        await self.db.refresh(policy)
        return QuotaPolicyResponse(
            daily_limit_tokens=policy.daily_limit_tokens,
            monthly_limit_tokens=policy.monthly_limit_tokens,
            total_limit_tokens=policy.total_limit_tokens,
            updated_by=policy.updated_by,
            updated_at=policy.updated_at,
        )

    # ---- 用户额度 --------------------------------------------------------

    @staticmethod
    def _build_item(
        user: User,
        policy: UserQuotaPolicy | None,
        usage_row: UserQuotaUsage | None,
        system_limits: tuple[int | None, int | None, int | None],
        today,
        month: str,
    ) -> AdminUserQuotaItem:
        """组装单个用户的额度详情。"""
        if policy is not None:
            mode = "custom"
            effective = (
                policy.daily_limit_tokens,
                policy.monthly_limit_tokens,
                policy.total_limit_tokens,
            )
            custom = QuotaLimits(
                daily_limit_tokens=policy.daily_limit_tokens,
                monthly_limit_tokens=policy.monthly_limit_tokens,
                total_limit_tokens=policy.total_limit_tokens,
            )
        else:
            mode = "inherit"
            effective = system_limits
            custom = None

        usage = usage_from_row(usage_row, today, month)
        reason = quota_blocked_reason(
            effective[0],
            effective[1],
            effective[2],
            usage.daily,
            usage.monthly,
            usage.total,
        )
        return AdminUserQuotaItem(
            user_id=user.id,
            email=user.email,
            nickname=user.nickname,
            role=UserRole(user.role),
            quota_mode=mode,
            custom=custom,
            effective=QuotaLimits(
                daily_limit_tokens=effective[0],
                monthly_limit_tokens=effective[1],
                total_limit_tokens=effective[2],
            ),
            usage=QuotaUsageSummary(
                daily_used_tokens=usage.daily,
                monthly_used_tokens=usage.monthly,
                total_used_tokens=usage.total,
            ),
            remaining=QuotaRemaining(
                daily_remaining_tokens=calc_remaining(effective[0], usage.daily),
                monthly_remaining_tokens=calc_remaining(effective[1], usage.monthly),
                total_remaining_tokens=calc_remaining(effective[2], usage.total),
            ),
            blocked=reason is not None,
        )

    async def _require_user(self, user_id: int) -> User:
        """校验用户存在且未删除，否则抛 404。"""
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在"
            )
        return user

    async def _get_user_item(
        self, user_id: int, now: datetime | None = None
    ) -> AdminUserQuotaItem:
        """读取单个用户的额度详情（操作后返回使用）。"""
        user = await self._require_user(user_id)
        system_limits = limits_from_system_policy(
            await self.quota_repo.get_system_policy()
        )
        policy = await self.quota_repo.get_user_policy(user_id)
        usage_row = await self.quota_repo.get_usage(user_id)
        today, month = stat_date_and_month(now)
        return self._build_item(user, policy, usage_row, system_limits, today, month)

    async def list_user_quotas(
        self, page: int, page_size: int, keyword: str = ""
    ) -> PageResponse[AdminUserQuotaItem]:
        """分页查询未删除用户的生效额度 / 已用 / 剩余。"""
        rows, total = await self.quota_repo.list_users_with_quotas(
            page=page, page_size=page_size, keyword=keyword
        )
        system_limits = limits_from_system_policy(
            await self.quota_repo.get_system_policy()
        )
        today, month = stat_date_and_month()
        items = [
            self._build_item(
                row["user"], row["policy"], row["usage"], system_limits, today, month
            )
            for row in rows
        ]
        return PageResponse[AdminUserQuotaItem](
            items=items, total=total, page=page, page_size=page_size
        )

    async def set_user_quota(
        self, admin_id: int, user_id: int, payload: AdminUserQuotaUpdate
    ) -> AdminUserQuotaItem:
        """整行覆盖用户自定义额度（行存在即进入自定义模式）。"""
        await self._require_user(user_id)
        await self.quota_repo.upsert_user_policy(
            user_id,
            daily_limit_tokens=payload.daily_limit_tokens,
            monthly_limit_tokens=payload.monthly_limit_tokens,
            total_limit_tokens=payload.total_limit_tokens,
            updated_by=admin_id,
        )
        await self.db.commit()
        return await self._get_user_item(user_id)

    async def reset_user_quota(self, user_id: int) -> None:
        """删除用户自定义额度，恢复跟随全局（幂等）。"""
        await self.quota_repo.delete_user_policy(user_id)
        await self.db.commit()

    # ---- 赠送 / 充值通用余量 ---------------------------------------------

    async def grant_total_quota(
        self,
        admin_id: int,
        user_id: int,
        kind: str,
        tokens: int,
        remark: str | None = None,
    ) -> AdminQuotaAdjustResult:
        """赠送 / 充值通用余量：若原跟随全局则复制生效全局策略为自定义行再累加。"""
        if kind not in ("grant", "recharge"):
            raise ValueError(f"不支持的调整类型：{kind}")
        await self._require_user(user_id)

        system_limits = limits_from_system_policy(
            await self.quota_repo.get_system_policy()
        )
        policy = await self.quota_repo.get_user_policy(user_id)
        created_custom = False

        if policy is None:
            daily_limit, monthly_limit, total_limit = system_limits
            if total_limit is None:
                action_text = "赠送" if kind == "grant" else "充值"
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"当前通用余量不限，无需{action_text}",
                )
            before_total = int(total_limit)
            after_total = before_total + tokens
            await self.quota_repo.upsert_user_policy(
                user_id,
                daily_limit_tokens=daily_limit,
                monthly_limit_tokens=monthly_limit,
                total_limit_tokens=after_total,
                updated_by=admin_id,
            )
            created_custom = True
        else:
            if policy.total_limit_tokens is None:
                action_text = "赠送" if kind == "grant" else "充值"
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"当前通用余量不限，无需{action_text}",
                )
            before_total = int(policy.total_limit_tokens)
            after_total = before_total + tokens
            await self.quota_repo.upsert_user_policy(
                user_id,
                daily_limit_tokens=policy.daily_limit_tokens,
                monthly_limit_tokens=policy.monthly_limit_tokens,
                total_limit_tokens=after_total,
                updated_by=admin_id,
            )

        adjustment = QuotaAdjustmentLog(
            user_id=user_id,
            operator_id=admin_id,
            action=kind,
            tokens=tokens,
            target_usage_log_id=None,
            scope=None,
            remark=remark,
            detail={
                "before_total_limit_tokens": before_total,
                "after_total_limit_tokens": after_total,
                "created_custom_policy": created_custom,
            },
        )
        await self.quota_repo.add_adjustment(adjustment)
        await self.db.commit()
        quota = await self._get_user_item(user_id)
        return AdminQuotaAdjustResult(quota=quota, adjustment_id=adjustment.id)

    # ---- 清零已用量 ------------------------------------------------------

    async def reset_usage(
        self,
        admin_id: int,
        user_id: int,
        scope: str,
        remark: str | None = None,
    ) -> AdminQuotaAdjustResult:
        """按范围清零用户已用量（不改额度限制、不删除历史用量流水）。"""
        await self._require_user(user_id)
        today, month = stat_date_and_month()
        before_row = await self.quota_repo.get_usage(user_id)
        before = usage_from_row(before_row, today, month)

        after_row = await self.quota_repo.reset_usage(user_id, scope, today, month)
        after = usage_from_row(after_row, today, month)

        if scope == "daily":
            cleared = before.daily
        elif scope == "monthly":
            cleared = before.monthly
        elif scope == "total":
            cleared = before.total
        else:  # all
            cleared = before.daily + before.monthly + before.total

        adjustment = QuotaAdjustmentLog(
            user_id=user_id,
            operator_id=admin_id,
            action="reset",
            tokens=cleared,
            target_usage_log_id=None,
            scope=scope,
            remark=remark,
            detail={
                "before": {
                    "daily_used_tokens": before.daily,
                    "monthly_used_tokens": before.monthly,
                    "total_used_tokens": before.total,
                },
                "after": {
                    "daily_used_tokens": after.daily,
                    "monthly_used_tokens": after.monthly,
                    "total_used_tokens": after.total,
                },
            },
        )
        await self.quota_repo.add_adjustment(adjustment)
        await self.db.commit()
        quota = await self._get_user_item(user_id)
        return AdminQuotaAdjustResult(quota=quota, adjustment_id=adjustment.id)

    # ---- 用量流水 / 回滚 / 调整流水 --------------------------------------

    async def list_usage_logs(
        self,
        user_id: int,
        page: int,
        page_size: int,
        include_rolled_back: bool = True,
    ) -> PageResponse[AdminUsageLogItem]:
        """分页查看某用户的默认模型用量流水。"""
        await self._require_user(user_id)
        rows, total = await self.quota_repo.list_usage_logs(
            user_id=user_id,
            page=page,
            page_size=page_size,
            include_rolled_back=include_rolled_back,
        )
        items = [
            AdminUsageLogItem(
                id=row.id,
                model_name=row.model_name,
                conversation_id=row.conversation_id,
                request_mode=row.request_mode,
                prompt_tokens=row.prompt_tokens,
                completion_tokens=row.completion_tokens,
                total_tokens=row.total_tokens,
                is_estimated=row.is_estimated,
                stat_date=row.stat_date,
                stat_month=row.stat_month,
                is_rolled_back=row.is_rolled_back,
                rolled_back_at=row.rolled_back_at,
                created_at=row.created_at,
            )
            for row in rows
        ]
        return PageResponse[AdminUsageLogItem](
            items=items, total=total, page=page, page_size=page_size
        )

    async def rollback_usage(
        self,
        admin_id: int,
        user_id: int,
        log_id: int,
        remark: str | None = None,
    ) -> AdminQuotaAdjustResult:
        """回滚一条未回滚的用量流水，并按规则扣回计数器。"""
        await self._require_user(user_id)
        log: ModelUsageLog | None = await self.quota_repo.get_usage_log(user_id, log_id)
        if log is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="用量记录不存在"
            )
        if log.is_rolled_back:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="该用量记录已回滚"
            )

        today, month = stat_date_and_month()
        before_row = await self.quota_repo.get_usage(user_id)
        before = usage_from_row(before_row, today, month)

        await self.quota_repo.mark_log_rolled_back(log, admin_id)
        after_row = await self.quota_repo.subtract_usage(
            user_id, log.total_tokens, log.stat_date, log.stat_month
        )
        after = usage_from_row(after_row, today, month)

        adjustment = QuotaAdjustmentLog(
            user_id=user_id,
            operator_id=admin_id,
            action="rollback",
            tokens=log.total_tokens,
            target_usage_log_id=log.id,
            scope=None,
            remark=remark,
            detail={
                "target_usage_log_id": log.id,
                "model_name": log.model_name,
                "prompt_tokens": log.prompt_tokens,
                "completion_tokens": log.completion_tokens,
                "total_tokens": log.total_tokens,
                "stat_date": str(log.stat_date),
                "stat_month": log.stat_month,
                "before": {
                    "daily_used_tokens": before.daily,
                    "monthly_used_tokens": before.monthly,
                    "total_used_tokens": before.total,
                },
                "after": {
                    "daily_used_tokens": after.daily,
                    "monthly_used_tokens": after.monthly,
                    "total_used_tokens": after.total,
                },
            },
        )
        await self.quota_repo.add_adjustment(adjustment)
        await self.db.commit()
        quota = await self._get_user_item(user_id)
        return AdminQuotaAdjustResult(quota=quota, adjustment_id=adjustment.id)

    async def list_adjustments(
        self, user_id: int, page: int, page_size: int
    ) -> PageResponse[AdminAdjustmentItem]:
        """分页查看某用户的额度调整流水。"""
        await self._require_user(user_id)
        rows, total = await self.quota_repo.list_adjustments(
            user_id=user_id, page=page, page_size=page_size
        )
        items = [
            AdminAdjustmentItem(
                id=row["adjustment"].id,
                user_id=row["adjustment"].user_id,
                operator_id=row["adjustment"].operator_id,
                operator_email=row["operator_email"],
                action=row["adjustment"].action,
                tokens=row["adjustment"].tokens,
                target_usage_log_id=row["adjustment"].target_usage_log_id,
                scope=row["adjustment"].scope,
                remark=row["adjustment"].remark,
                detail=row["adjustment"].detail,
                created_at=row["adjustment"].created_at,
            )
            for row in rows
        ]
        return PageResponse[AdminAdjustmentItem](
            items=items, total=total, page=page, page_size=page_size
        )
