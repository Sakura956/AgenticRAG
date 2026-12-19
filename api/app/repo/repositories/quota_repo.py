"""全局默认模型配额数据访问层。

负责：
- 全局默认额度策略（system_quota_policies 单行）
- 用户自定义额度（user_quota_policies）
- 用户已用量计数器（user_quota_usages）
- 默认模型用量流水（model_usage_logs）
- 额度调整流水（quota_adjustment_logs）

所有写操作只 flush 不 commit，事务边界由 service 控制。
"""
from datetime import date, datetime

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import (
    ModelUsageLog,
    QuotaAdjustmentLog,
    SystemQuotaPolicy,
    User,
    UserQuotaPolicy,
    UserQuotaUsage,
)
from app.repo.repositories.admin_repo import escape_like

# 单行配置固定主键
_SINGLETON_ID = 1


class QuotaRepo:
    """配额相关表的读写。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ---- 全局默认额度策略（单行） ----------------------------------------

    async def get_system_policy(self) -> SystemQuotaPolicy | None:
        """读取全局默认额度策略，未初始化时返回 None（由 service 按三项 0 兜底）。"""
        stmt = select(SystemQuotaPolicy).where(SystemQuotaPolicy.id == _SINGLETON_ID)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_system_policy(
        self,
        *,
        daily_limit_tokens: int | None,
        monthly_limit_tokens: int | None,
        total_limit_tokens: int | None,
        updated_by: int | None,
    ) -> SystemQuotaPolicy:
        """全量覆盖全局默认额度策略（存在则更新、不存在则插入 id=1）。"""
        policy = await self.get_system_policy()
        if policy is None:
            policy = SystemQuotaPolicy(
                id=_SINGLETON_ID,
                daily_limit_tokens=daily_limit_tokens,
                monthly_limit_tokens=monthly_limit_tokens,
                total_limit_tokens=total_limit_tokens,
                updated_by=updated_by,
            )
            self.db.add(policy)
        else:
            policy.daily_limit_tokens = daily_limit_tokens
            policy.monthly_limit_tokens = monthly_limit_tokens
            policy.total_limit_tokens = total_limit_tokens
            policy.updated_by = updated_by
        await self.db.flush()
        return policy

    # ---- 用户自定义额度 --------------------------------------------------

    async def get_user_policy(self, user_id: int) -> UserQuotaPolicy | None:
        """读取某用户的自定义额度（无则返回 None，表示跟随全局）。"""
        stmt = select(UserQuotaPolicy).where(UserQuotaPolicy.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_user_policy(
        self,
        user_id: int,
        *,
        daily_limit_tokens: int | None,
        monthly_limit_tokens: int | None,
        total_limit_tokens: int | None,
        updated_by: int | None,
    ) -> UserQuotaPolicy:
        """整行覆盖某用户的自定义额度。"""
        policy = await self.get_user_policy(user_id)
        if policy is None:
            policy = UserQuotaPolicy(
                user_id=user_id,
                daily_limit_tokens=daily_limit_tokens,
                monthly_limit_tokens=monthly_limit_tokens,
                total_limit_tokens=total_limit_tokens,
                updated_by=updated_by,
            )
            self.db.add(policy)
        else:
            policy.daily_limit_tokens = daily_limit_tokens
            policy.monthly_limit_tokens = monthly_limit_tokens
            policy.total_limit_tokens = total_limit_tokens
            policy.updated_by = updated_by
        await self.db.flush()
        return policy

    async def delete_user_policy(self, user_id: int) -> None:
        """删除某用户的自定义额度（恢复跟随全局），不存在时幂等。"""
        policy = await self.get_user_policy(user_id)
        if policy is not None:
            await self.db.delete(policy)
            await self.db.flush()

    async def list_users_with_quotas(
        self,
        page: int,
        page_size: int,
        keyword: str = "",
    ) -> tuple[list[dict], int]:
        """分页查询未删除用户，并一次性带出各自的自定义额度与用量计数器。"""
        conditions = [User.is_deleted.is_(False)]
        kw = keyword.strip()
        if kw:
            pattern = f"%{escape_like(kw)}%"
            conditions.append(
                or_(
                    User.email.like(pattern, escape="\\"),
                    User.nickname.like(pattern, escape="\\"),
                )
            )

        stmt = (
            select(User, UserQuotaPolicy, UserQuotaUsage)
            .select_from(User)
            .outerjoin(UserQuotaPolicy, UserQuotaPolicy.user_id == User.id)
            .outerjoin(UserQuotaUsage, UserQuotaUsage.user_id == User.id)
            .where(*conditions)
            .order_by(User.created_at.desc(), User.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.db.execute(stmt)).all()

        count_stmt = select(func.count()).select_from(User).where(*conditions)
        total = int((await self.db.execute(count_stmt)).scalar_one())

        items = [
            {"user": row[0], "policy": row[1], "usage": row[2]} for row in rows
        ]
        return items, total

    # ---- 用户已用量计数器 ------------------------------------------------

    async def get_usage(self, user_id: int) -> UserQuotaUsage | None:
        """读取某用户的已用量计数器行。"""
        stmt = select(UserQuotaUsage).where(UserQuotaUsage.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_usages_by_users(
        self, user_ids: list[int]
    ) -> dict[int, UserQuotaUsage]:
        """批量读取用户已用量计数器（避免 N+1）。"""
        if not user_ids:
            return {}
        stmt = select(UserQuotaUsage).where(UserQuotaUsage.user_id.in_(user_ids))
        rows = (await self.db.execute(stmt)).scalars().all()
        return {row.user_id: row for row in rows}

    async def ensure_usage_row(self, user_id: int) -> UserQuotaUsage:
        """确保某用户的计数器行存在（首次记账 / 后台操作时创建）。"""
        row = await self.get_usage(user_id)
        if row is None:
            row = UserQuotaUsage(
                user_id=user_id,
                daily_used_tokens=0,
                daily_period=None,
                monthly_used_tokens=0,
                monthly_period=None,
                total_used_tokens=0,
            )
            self.db.add(row)
            await self.db.flush()
        return row

    async def add_usage(
        self,
        user_id: int,
        tokens: int,
        stat_date: date,
        stat_month: str,
    ) -> UserQuotaUsage:
        """记账：同一 SQL 内惰性刷新日 / 月周期并累加三个计数器。"""
        tokens = max(0, int(tokens))
        row = await self.get_usage(user_id)
        if row is None:
            row = UserQuotaUsage(
                user_id=user_id,
                daily_used_tokens=tokens,
                daily_period=stat_date,
                monthly_used_tokens=tokens,
                monthly_period=stat_month,
                total_used_tokens=tokens,
            )
            self.db.add(row)
            await self.db.flush()
            return row

        stmt = (
            update(UserQuotaUsage)
            .where(UserQuotaUsage.user_id == user_id)
            .values(
                daily_used_tokens=case(
                    (
                        UserQuotaUsage.daily_period == stat_date,
                        UserQuotaUsage.daily_used_tokens,
                    ),
                    else_=0,
                )
                + tokens,
                daily_period=stat_date,
                monthly_used_tokens=case(
                    (
                        UserQuotaUsage.monthly_period == stat_month,
                        UserQuotaUsage.monthly_used_tokens,
                    ),
                    else_=0,
                )
                + tokens,
                monthly_period=stat_month,
                total_used_tokens=UserQuotaUsage.total_used_tokens + tokens,
                updated_at=func.now(),
            )
            .execution_options(synchronize_session=False)
        )
        await self.db.execute(stmt)
        await self.db.refresh(row)
        return row

    async def reset_usage(
        self,
        user_id: int,
        scope: str,
        today: date,
        month: str,
    ) -> UserQuotaUsage:
        """按 scope 清零已用量计数器并刷新对应周期字段。"""
        row = await self.ensure_usage_row(user_id)
        values: dict = {"updated_at": func.now()}
        if scope == "daily":
            values.update(daily_used_tokens=0, daily_period=today)
        elif scope == "monthly":
            values.update(monthly_used_tokens=0, monthly_period=month)
        elif scope == "total":
            values.update(total_used_tokens=0)
        elif scope == "all":
            values.update(
                daily_used_tokens=0,
                daily_period=today,
                monthly_used_tokens=0,
                monthly_period=month,
                total_used_tokens=0,
            )
        else:
            raise ValueError(f"不支持的清零范围：{scope}")

        stmt = (
            update(UserQuotaUsage)
            .where(UserQuotaUsage.user_id == user_id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        await self.db.execute(stmt)
        await self.db.refresh(row)
        return row

    async def subtract_usage(
        self,
        user_id: int,
        tokens: int,
        log_stat_date: date,
        log_stat_month: str,
    ) -> UserQuotaUsage | None:
        """回滚扣回：累计用量总是扣回；日 / 月仅在流水周期等于当前计数器周期时扣回。"""
        row = await self.get_usage(user_id)
        if row is None:
            return None
        tokens = max(0, int(tokens))

        daily_used = case(
            (
                and_(
                    UserQuotaUsage.daily_period == log_stat_date,
                    UserQuotaUsage.daily_used_tokens > tokens,
                ),
                UserQuotaUsage.daily_used_tokens - tokens,
            ),
            (UserQuotaUsage.daily_period == log_stat_date, 0),
            else_=UserQuotaUsage.daily_used_tokens,
        )
        monthly_used = case(
            (
                and_(
                    UserQuotaUsage.monthly_period == log_stat_month,
                    UserQuotaUsage.monthly_used_tokens > tokens,
                ),
                UserQuotaUsage.monthly_used_tokens - tokens,
            ),
            (UserQuotaUsage.monthly_period == log_stat_month, 0),
            else_=UserQuotaUsage.monthly_used_tokens,
        )
        total_used = case(
            (UserQuotaUsage.total_used_tokens > tokens, UserQuotaUsage.total_used_tokens - tokens),
            else_=0,
        )

        stmt = (
            update(UserQuotaUsage)
            .where(UserQuotaUsage.user_id == user_id)
            .values(
                daily_used_tokens=daily_used,
                monthly_used_tokens=monthly_used,
                total_used_tokens=total_used,
                updated_at=func.now(),
            )
            .execution_options(synchronize_session=False)
        )
        await self.db.execute(stmt)
        await self.db.refresh(row)
        return row

    # ---- 默认模型用量流水 ------------------------------------------------

    async def add_usage_log(self, log: ModelUsageLog) -> ModelUsageLog:
        """新增一条用量流水并 flush 拿到主键。"""
        self.db.add(log)
        await self.db.flush()
        return log

    async def list_usage_logs(
        self,
        user_id: int,
        page: int,
        page_size: int,
        include_rolled_back: bool = True,
    ) -> tuple[list[ModelUsageLog], int]:
        """分页查询某用户的用量流水（按时间倒序）。"""
        conditions = [ModelUsageLog.user_id == user_id]
        if not include_rolled_back:
            conditions.append(ModelUsageLog.is_rolled_back.is_(False))
        stmt = (
            select(ModelUsageLog)
            .where(*conditions)
            .order_by(ModelUsageLog.created_at.desc(), ModelUsageLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        count_stmt = (
            select(func.count()).select_from(ModelUsageLog).where(*conditions)
        )
        total = int((await self.db.execute(count_stmt)).scalar_one())
        return rows, total

    async def get_usage_log(
        self, user_id: int, log_id: int
    ) -> ModelUsageLog | None:
        """按用户 + 流水 id 查询一条用量记录（跨用户查不到）。"""
        stmt = select(ModelUsageLog).where(
            ModelUsageLog.id == log_id, ModelUsageLog.user_id == user_id
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def mark_log_rolled_back(
        self,
        log: ModelUsageLog,
        operator_id: int,
        rolled_back_at: datetime | None = None,
    ) -> ModelUsageLog:
        """把用量流水标记为已回滚。"""
        log.is_rolled_back = True
        log.rolled_back_at = rolled_back_at or datetime.now()
        log.rolled_back_by = operator_id
        await self.db.flush()
        return log

    # ---- 额度调整流水 ----------------------------------------------------

    async def add_adjustment(
        self, adjustment: QuotaAdjustmentLog
    ) -> QuotaAdjustmentLog:
        """新增一条额度调整流水并 flush 拿到主键。"""
        self.db.add(adjustment)
        await self.db.flush()
        return adjustment

    async def list_adjustments(
        self, user_id: int, page: int, page_size: int
    ) -> tuple[list[dict], int]:
        """分页查询某用户的额度调整流水，并带出操作人邮箱。"""
        stmt = (
            select(QuotaAdjustmentLog, User.email)
            .select_from(QuotaAdjustmentLog)
            .outerjoin(User, User.id == QuotaAdjustmentLog.operator_id)
            .where(QuotaAdjustmentLog.user_id == user_id)
            .order_by(QuotaAdjustmentLog.created_at.desc(), QuotaAdjustmentLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.db.execute(stmt)).all()
        count_stmt = (
            select(func.count())
            .select_from(QuotaAdjustmentLog)
            .where(QuotaAdjustmentLog.user_id == user_id)
        )
        total = int((await self.db.execute(count_stmt)).scalar_one())
        items = [
            {"adjustment": row[0], "operator_email": row[1]} for row in rows
        ]
        return items, total
