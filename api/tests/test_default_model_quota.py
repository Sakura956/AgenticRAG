"""全局默认模型与用量配额核心逻辑测试（不依赖 MySQL / Redis）。"""
import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.service import default_model_service
from app.service import chat_service as chat_service_module
from app.service.chat_service import ChatService, _RoundMeter
from app.service.default_model_service import DefaultModelAdminService
from app.service.quota_service import (
    QuotaService,
    UsageCollector,
    calc_remaining,
    estimate_tokens,
    quota_blocked_reason,
    stat_date_and_month,
    usage_from_row,
)
from app.types.auth import UserResponse, UserRole
from app.types.chat import QuotaSnapshot
from app.types.default_model import (
    AdminDefaultModelUpdate,
    AdminUserQuotaUpdate,
    ModelSource,
    QuotaAdjustRequest,
    QuotaPolicyPayload,
    ResetUsageRequest,
    ResolvedChatModel,
)


# ---- 内存假仓储（服务层逻辑测试用） --------------------------------------


class FakeDb:
    """只记录 commit / rollback 的假会话。"""

    def __init__(self) -> None:
        self.commit_count = 0
        self.rollback_count = 0

    async def commit(self) -> None:
        self.commit_count += 1

    async def rollback(self) -> None:
        self.rollback_count += 1

    async def refresh(self, _obj) -> None:
        return None


class FakeUserRepo:
    def __init__(self, users: list | None = None) -> None:
        self.users = {u.id: u for u in (users or [])}

    async def get_by_id(self, user_id: int):
        return self.users.get(user_id)


class FakeSystemModelRepo:
    def __init__(self) -> None:
        self.row = None

    async def get(self):
        return self.row

    async def upsert(self, *, base_url, model_name, api_key_encrypted, updated_by):
        now = datetime.now()
        if self.row is None:
            self.row = SimpleNamespace(
                id=1,
                base_url=base_url,
                model_name=model_name,
                api_key_encrypted=api_key_encrypted,
                updated_by=updated_by,
                created_at=now,
                updated_at=now,
            )
        else:
            self.row.base_url = base_url
            self.row.model_name = model_name
            self.row.api_key_encrypted = api_key_encrypted
            self.row.updated_by = updated_by
            self.row.updated_at = now
        return self.row

    async def delete(self) -> None:
        self.row = None


class FakeModelConfigRepo:
    def __init__(self, personal=None, org_configs=None) -> None:
        self.personal = personal
        self.org_configs = org_configs or {}

    async def get_default(self, user_id: int, org_id: int | None = None):
        if org_id is None:
            return self.personal
        return self.org_configs.get((user_id, org_id))


class FakeQuotaRepo:
    """带内存状态的配额仓储替身，模拟真实仓库的周期折算与聚合语义。"""

    def __init__(self, db: FakeDb | None = None) -> None:
        self.db = db
        self.system_policy = None
        self.user_policies: dict[int, object] = {}
        self.usages: dict[int, object] = {}
        self.logs: list = []
        self.adjustments: list = []
        self.user_rows: list[dict] = []
        self._next_id = 1

    async def get_system_policy(self):
        return self.system_policy

    async def upsert_system_policy(
        self,
        *,
        daily_limit_tokens,
        monthly_limit_tokens,
        total_limit_tokens,
        updated_by,
    ):
        now = datetime.now()
        if self.system_policy is None:
            self.system_policy = SimpleNamespace(
                id=1,
                daily_limit_tokens=daily_limit_tokens,
                monthly_limit_tokens=monthly_limit_tokens,
                total_limit_tokens=total_limit_tokens,
                updated_by=updated_by,
                created_at=now,
                updated_at=now,
            )
        else:
            self.system_policy.daily_limit_tokens = daily_limit_tokens
            self.system_policy.monthly_limit_tokens = monthly_limit_tokens
            self.system_policy.total_limit_tokens = total_limit_tokens
            self.system_policy.updated_by = updated_by
            self.system_policy.updated_at = now
        return self.system_policy

    async def get_user_policy(self, user_id: int):
        return self.user_policies.get(user_id)

    async def upsert_user_policy(
        self,
        user_id: int,
        *,
        daily_limit_tokens,
        monthly_limit_tokens,
        total_limit_tokens,
        updated_by,
    ):
        policy = self.user_policies.get(user_id)
        if policy is None:
            policy = SimpleNamespace(
                id=len(self.user_policies) + 1,
                user_id=user_id,
                daily_limit_tokens=daily_limit_tokens,
                monthly_limit_tokens=monthly_limit_tokens,
                total_limit_tokens=total_limit_tokens,
                updated_by=updated_by,
                updated_at=datetime.now(),
            )
            self.user_policies[user_id] = policy
        else:
            policy.daily_limit_tokens = daily_limit_tokens
            policy.monthly_limit_tokens = monthly_limit_tokens
            policy.total_limit_tokens = total_limit_tokens
            policy.updated_by = updated_by
            policy.updated_at = datetime.now()
        return policy

    async def delete_user_policy(self, user_id: int) -> None:
        self.user_policies.pop(user_id, None)

    async def list_users_with_quotas(self, page: int, page_size: int, keyword: str = ""):
        kw = keyword.strip()
        rows = []
        for row in self.user_rows:
            user = row["user"]
            if kw and kw not in user.email and kw not in user.nickname:
                continue
            rows.append(
                {
                    "user": user,
                    "policy": self.user_policies.get(user.id),
                    "usage": self.usages.get(user.id),
                }
            )
        start = (page - 1) * page_size
        return rows[start : start + page_size], len(rows)

    async def get_usage(self, user_id: int):
        return self.usages.get(user_id)

    async def get_usages_by_users(self, user_ids: list[int]):
        return {uid: self.usages[uid] for uid in user_ids if uid in self.usages}

    async def ensure_usage_row(self, user_id: int):
        row = self.usages.get(user_id)
        if row is None:
            row = SimpleNamespace(
                user_id=user_id,
                daily_used_tokens=0,
                daily_period=None,
                monthly_used_tokens=0,
                monthly_period=None,
                total_used_tokens=0,
            )
            self.usages[user_id] = row
        return row

    async def add_usage(self, user_id: int, tokens: int, stat_date: date, stat_month: str):
        row = await self.ensure_usage_row(user_id)
        if row.daily_period != stat_date:
            row.daily_used_tokens = 0
        if row.monthly_period != stat_month:
            row.monthly_used_tokens = 0
        row.daily_used_tokens += tokens
        row.daily_period = stat_date
        row.monthly_used_tokens += tokens
        row.monthly_period = stat_month
        row.total_used_tokens += tokens
        return row

    async def reset_usage(self, user_id: int, scope: str, today: date, month: str):
        row = await self.ensure_usage_row(user_id)
        if scope in ("daily", "all"):
            row.daily_used_tokens = 0
            row.daily_period = today
        if scope in ("monthly", "all"):
            row.monthly_used_tokens = 0
            row.monthly_period = month
        if scope in ("total", "all"):
            row.total_used_tokens = 0
        return row

    async def subtract_usage(
        self, user_id: int, tokens: int, log_stat_date: date, log_stat_month: str
    ):
        row = self.usages.get(user_id)
        if row is None:
            return None
        row.total_used_tokens = max(0, row.total_used_tokens - tokens)
        if row.daily_period == log_stat_date:
            row.daily_used_tokens = max(0, row.daily_used_tokens - tokens)
        if row.monthly_period == log_stat_month:
            row.monthly_used_tokens = max(0, row.monthly_used_tokens - tokens)
        return row

    async def add_usage_log(self, log):
        log.id = self._next_id
        self._next_id += 1
        log.created_at = datetime.now()
        self.logs.append(log)
        return log

    async def list_usage_logs(
        self, user_id: int, page: int, page_size: int, include_rolled_back: bool = True
    ):
        rows = [
            log
            for log in self.logs
            if log.user_id == user_id
            and (include_rolled_back or not log.is_rolled_back)
        ]
        start = (page - 1) * page_size
        return rows[start : start + page_size], len(rows)

    async def get_usage_log(self, user_id: int, log_id: int):
        for log in self.logs:
            if log.user_id == user_id and log.id == log_id:
                return log
        return None

    async def mark_log_rolled_back(self, log, operator_id: int, rolled_back_at=None):
        log.is_rolled_back = True
        log.rolled_back_at = rolled_back_at or datetime.now()
        log.rolled_back_by = operator_id
        return log

    async def add_adjustment(self, adjustment):
        adjustment.id = self._next_id
        self._next_id += 1
        adjustment.created_at = datetime.now()
        self.adjustments.append(adjustment)
        return adjustment

    async def list_adjustments(self, user_id: int, page: int, page_size: int):
        rows = [a for a in self.adjustments if a.user_id == user_id]
        start = (page - 1) * page_size
        items = [
            {"adjustment": a, "operator_email": "admin@example.com"}
            for a in rows[start : start + page_size]
        ]
        return items, len(rows)


def _make_user(
    user_id: int = 2,
    email: str | None = None,
    role: str = "user",
    nickname: str = "alice",
):
    return SimpleNamespace(
        id=user_id,
        email=email or f"user{user_id}@example.com",
        nickname=nickname,
        role=role,
        is_deleted=False,
    )


def _make_quota_service(
    *,
    users: list | None = None,
    personal=None,
    system_config=None,
    db: FakeDb | None = None,
):
    db = db or FakeDb()
    service = QuotaService(db)
    service.repo = FakeQuotaRepo(db)
    service.user_repo = FakeUserRepo(users or [_make_user()])
    service.model_config_repo = FakeModelConfigRepo(personal=personal)
    service.system_model_repo = FakeSystemModelRepo()
    if system_config is not None:
        service.system_model_repo.row = system_config
    return service, db


def _make_admin_service(
    *,
    users: list | None = None,
    db: FakeDb | None = None,
):
    db = db or FakeDb()
    service = DefaultModelAdminService(db)
    service.model_repo = FakeSystemModelRepo()
    service.quota_repo = FakeQuotaRepo(db)
    service.user_repo = FakeUserRepo(
        users or [_make_user(1, email="admin@example.com", role="super_admin"), _make_user(2)]
    )
    return service, db


# ---- 1. 纯函数：估算 / 时区 / 剩余 / 文案 ---------------------------------


def test_estimate_tokens_rule() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("你好") == 2
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcdefgh") == 2
    assert estimate_tokens("你好abc") == 3  # ceil(2 + 0.75)
    assert estimate_tokens("a") == 1  # ceil(0.25)


def test_stat_date_and_month_uses_shanghai_timezone() -> None:
    # UTC 15:59:59 → 上海 23:59:59，仍属当天
    dt_before = datetime(2026, 12, 19, 15, 59, 59, tzinfo=timezone.utc)
    assert stat_date_and_month(dt_before) == (date(2026, 12, 19), "2026-12")
    # UTC 16:00:00 → 上海次日 00:00:00
    dt_after = datetime(2026, 12, 19, 16, 0, 0, tzinfo=timezone.utc)
    assert stat_date_and_month(dt_after) == (date(2026, 12, 20), "2026-12")
    # 跨月：UTC 12-31 16:00 → 上海 01-01 00:00
    month_next = datetime(2026, 12, 31, 16, 0, 0, tzinfo=timezone.utc)
    assert stat_date_and_month(month_next) == (date(2027, 1, 1), "2027-01")


def test_calc_remaining_and_blocked_reason_priority() -> None:
    assert calc_remaining(None, 100) is None
    assert calc_remaining(0, 0) == 0
    assert calc_remaining(100, 30) == 70
    assert calc_remaining(100, 150) == 0

    assert quota_blocked_reason(None, None, None, 999, 999, 999) is None
    assert quota_blocked_reason(100, 1000, 5000, 50, 100, 100) is None

    daily_msg = quota_blocked_reason(100, 0, 0, 100, 100, 100)
    assert daily_msg is not None and "每日限额 100 tokens" in daily_msg
    monthly_msg = quota_blocked_reason(100, 200, 0, 50, 200, 100)
    assert monthly_msg is not None and "每月限额 200 tokens" in monthly_msg
    total_msg = quota_blocked_reason(100, 200, 300, 50, 100, 300)
    assert total_msg is not None and "总额度 300 tokens" in total_msg


def test_usage_collector_real_usage_and_estimate() -> None:
    collector = UsageCollector()
    collector.add(
        {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        "忽略",
        "忽略",
    )
    assert collector.is_estimated is False
    assert collector.calls == 1
    assert collector.prompt_tokens == 10
    assert collector.completion_tokens == 5
    assert collector.total_tokens == 15

    # 无 usage 时按文本估算：输入 "你好abcd" = 2 + 1 = 3；输出 "abc" = 1
    collector.add(None, "你好abcd", "abc")
    assert collector.is_estimated is True
    assert collector.calls == 2
    assert collector.prompt_tokens == 13
    assert collector.completion_tokens == 6
    assert collector.total_tokens == 19


def test_usage_from_row_period_rollover() -> None:
    today = date(2026, 12, 19)
    row = SimpleNamespace(
        daily_used_tokens=10,
        daily_period=date(2026, 12, 18),
        monthly_used_tokens=20,
        monthly_period="2026-11",
        total_used_tokens=30,
    )
    usage = usage_from_row(row, today, "2026-12")
    assert (usage.daily, usage.monthly, usage.total) == (0, 0, 30)

    row.daily_period = today
    row.monthly_period = "2026-12"
    usage = usage_from_row(row, today, "2026-12")
    assert (usage.daily, usage.monthly, usage.total) == (10, 20, 30)

    assert usage_from_row(None, today, "2026-12").total == 0


# ---- 2. 生效策略 / 校验 / 用户状态 ---------------------------------------


def test_effective_limits_inherit_custom_and_missing_default() -> None:
    service, _ = _make_quota_service()
    assert asyncio.run(service.get_effective_limits(2)) == (0, 0, 0)

    # 全局策略：每日 100、每月不限制、通用 500
    service.repo.system_policy = SimpleNamespace(
        daily_limit_tokens=100,
        monthly_limit_tokens=None,
        total_limit_tokens=500,
    )
    assert asyncio.run(service.get_effective_limits(2)) == (100, None, 500)

    # 用户自定义整行覆盖（每日不限制、每月 0、通用 50）
    service.repo.user_policies[2] = SimpleNamespace(
        daily_limit_tokens=None,
        monthly_limit_tokens=0,
        total_limit_tokens=50,
    )
    assert asyncio.run(service.get_effective_limits(2)) == (None, 0, 50)


def test_ensure_allowed_blocks_and_exempts() -> None:
    service, _ = _make_quota_service()
    # 初始全 0：普通用户被 429 拦截
    with pytest.raises(HTTPException) as exc:
        asyncio.run(service.ensure_allowed(2, is_admin=False, model_source=ModelSource.SYSTEM_DEFAULT))
    assert exc.value.status_code == 429
    assert "每日限额 0 tokens" in exc.value.detail

    # super_admin 豁免
    assert asyncio.run(service.ensure_allowed(2, is_admin=True)) is None
    # 非系统默认模型不校验
    assert (
        asyncio.run(
            service.ensure_allowed(2, is_admin=False, model_source=ModelSource.PERSONAL)
        )
        is None
    )

    # 设置额度后放行并返回剩余快照
    service.repo.system_policy = SimpleNamespace(
        daily_limit_tokens=100,
        monthly_limit_tokens=1000,
        total_limit_tokens=500,
    )
    service.repo.usages[2] = SimpleNamespace(
        daily_used_tokens=10,
        daily_period=date.today(),
        monthly_used_tokens=20,
        monthly_period=date.today().strftime("%Y-%m"),
        total_used_tokens=30,
    )
    snapshot = asyncio.run(service.ensure_allowed(2, is_admin=False))
    assert snapshot is not None
    assert snapshot.daily_remaining == 90
    assert snapshot.monthly_remaining == 980
    assert snapshot.total_remaining == 470
    assert snapshot.blocked is False


def test_get_status_configured_exempt_and_initial_blocked() -> None:
    system_config = SimpleNamespace(
        base_url="https://api.deepseek.com",
        model_name="deepseek-chat",
        api_key_encrypted="enc:secret",
    )
    service, _ = _make_quota_service(
        users=[_make_user(2, role="user"), _make_user(1, role="super_admin")],
        system_config=system_config,
    )
    status = asyncio.run(service.get_status(2))
    assert status.configured is True
    assert status.model_name == "deepseek-chat"
    assert status.using_default is True
    assert status.exempt is False
    assert status.blocked is True
    assert status.blocked_reason and "每日限额 0 tokens" in status.blocked_reason
    assert status.daily.limit == 0 and status.daily.remaining == 0
    assert status.monthly.limit == 0 and status.total.limit == 0
    assert status.daily.reset_at is not None
    assert status.monthly.reset_at is not None
    assert status.total.reset_at is None

    admin_status = asyncio.run(service.get_status(1))
    assert admin_status.exempt is True
    assert admin_status.blocked is False
    assert admin_status.blocked_reason is None

    # 个人默认配置存在时 using_default=False
    service.model_config_repo.personal = SimpleNamespace(
        base_url="https://x", api_key_encrypted="enc:y", model_name="m"
    )
    status2 = asyncio.run(service.get_status(2))
    assert status2.using_default is False

    # 系统默认模型未配置
    service.system_model_repo.row = None
    status3 = asyncio.run(service.get_status(2))
    assert status3.configured is False
    assert status3.model_name is None


def test_record_usage_writes_log_and_counters() -> None:
    service, _ = _make_quota_service()
    collector = UsageCollector()
    collector.add(
        {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}
    )
    now = datetime(2026, 12, 19, 10, 0, tzinfo=timezone(timedelta(hours=8)))
    log = asyncio.run(
        service.record_usage(
            2,
            collector,
            conversation_id=9,
            mode="stream",
            model_name="deepseek-chat",
            now=now,
        )
    )
    assert log.total_tokens == 20
    assert log.stat_date == date(2026, 12, 19)
    assert log.stat_month == "2026-12"
    assert log.request_mode == "stream"
    assert log.model_name == "deepseek-chat"
    assert len(service.repo.logs) == 1
    row = service.repo.usages[2]
    assert row.daily_used_tokens == 20
    assert row.monthly_used_tokens == 20
    assert row.total_used_tokens == 20


# ---- 3. 管理端：模型配置与参数校验 ---------------------------------------


def _patch_crypto(monkeypatch) -> None:
    monkeypatch.setattr(
        default_model_service, "encrypt_secret", lambda s: "enc:" + s
    )
    monkeypatch.setattr(
        default_model_service,
        "decrypt_secret",
        lambda s: s[4:] if s.startswith("enc:") else s,
    )


def test_admin_default_model_crud_and_key_masking(monkeypatch) -> None:
    _patch_crypto(monkeypatch)
    service, db = _make_admin_service()
    admin_id = 1

    info = asyncio.run(service.get_default_model())
    assert info.configured is False
    assert info.api_key_masked is None

    # 首次配置必须填写 api_key
    req_no_key = AdminDefaultModelUpdate(
        base_url="https://api.deepseek.com", model_name="deepseek-chat", api_key=None
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(service.set_default_model(admin_id, req_no_key))
    assert exc.value.status_code == 400

    req = AdminDefaultModelUpdate(
        base_url=" https://api.deepseek.com ", model_name=" deepseek-chat ", api_key="sk-test-abcd"
    )
    saved = asyncio.run(service.set_default_model(admin_id, req))
    assert saved.configured is True
    assert saved.base_url == "https://api.deepseek.com"
    assert saved.model_name == "deepseek-chat"
    assert saved.api_key_masked == "****abcd"
    assert saved.updated_by_email == "admin@example.com"
    assert "sk-test-abcd" not in saved.model_dump_json()
    assert service.model_repo.row.api_key_encrypted == "enc:sk-test-abcd"

    # 更新时 api_key 留空保持原密文
    update = AdminDefaultModelUpdate(
        base_url="https://api.deepseek.com/v1", model_name="deepseek-reasoner", api_key="  "
    )
    updated = asyncio.run(service.set_default_model(admin_id, update))
    assert updated.base_url == "https://api.deepseek.com/v1"
    assert updated.model_name == "deepseek-reasoner"
    assert service.model_repo.row.api_key_encrypted == "enc:sk-test-abcd"
    assert updated.api_key_masked == "****abcd"

    # 清空（幂等）
    asyncio.run(service.clear_default_model())
    asyncio.run(service.clear_default_model())
    assert service.model_repo.row is None

    # 参数校验
    with pytest.raises(ValidationError):
        AdminDefaultModelUpdate(base_url="ftp://x", model_name="m")
    with pytest.raises(ValidationError):
        AdminDefaultModelUpdate(base_url="https://x", model_name="   ")
    with pytest.raises(ValidationError):
        QuotaPolicyPayload(
            daily_limit_tokens=-1, monthly_limit_tokens=0, total_limit_tokens=0
        )
    with pytest.raises(ValidationError):
        QuotaAdjustRequest(tokens=0)
    with pytest.raises(ValidationError):
        ResetUsageRequest(scope="week")  # type: ignore[arg-type]


def test_quota_policy_get_defaults_to_zero_and_update() -> None:
    service, _ = _make_admin_service()
    policy = asyncio.run(service.get_quota_policy())
    assert (policy.daily_limit_tokens, policy.monthly_limit_tokens, policy.total_limit_tokens) == (
        0,
        0,
        0,
    )
    assert policy.updated_at is None

    saved = asyncio.run(
        service.set_quota_policy(
            1,
            QuotaPolicyPayload(
                daily_limit_tokens=100,
                monthly_limit_tokens=None,
                total_limit_tokens=500,
            ),
        )
    )
    assert saved.daily_limit_tokens == 100
    assert saved.monthly_limit_tokens is None
    assert saved.total_limit_tokens == 500
    assert saved.updated_by == 1
    assert saved.updated_at is not None


# ---- 4. 管理端：用户额度 / 赠送 / 充值 / 清零 / 回滚 ------------------------


def _seed_admin_users(service: DefaultModelAdminService):
    service.quota_repo.system_policy = SimpleNamespace(
        daily_limit_tokens=1000,
        monthly_limit_tokens=10000,
        total_limit_tokens=500,
    )
    user = service.user_repo.users[2]
    service.quota_repo.user_rows = [{"user": user, "policy": None, "usage": None}]


def test_list_user_quotas_inherit_and_custom() -> None:
    service, _ = _make_admin_service()
    _seed_admin_users(service)
    page = asyncio.run(service.list_user_quotas(1, 20))
    assert page.total == 1
    item = page.items[0]
    assert item.user_id == 2
    assert item.quota_mode == "inherit"
    assert item.custom is None
    assert item.effective.daily_limit_tokens == 1000
    assert item.remaining.daily_remaining_tokens == 1000
    assert item.blocked is False

    asyncio.run(
        service.set_user_quota(
            1,
            2,
            AdminUserQuotaUpdate(
                daily_limit_tokens=50,
                monthly_limit_tokens=None,
                total_limit_tokens=200,
            ),
        )
    )
    page2 = asyncio.run(service.list_user_quotas(1, 20))
    item2 = page2.items[0]
    assert item2.quota_mode == "custom"
    assert item2.custom is not None
    assert item2.custom.daily_limit_tokens == 50
    assert item2.custom.monthly_limit_tokens is None
    assert item2.effective.total_limit_tokens == 200

    asyncio.run(service.reset_user_quota(2))
    page3 = asyncio.run(service.list_user_quotas(1, 20))
    assert page3.items[0].quota_mode == "inherit"


def test_grant_and_recharge_quota() -> None:
    service, _ = _make_admin_service()
    _seed_admin_users(service)

    result = asyncio.run(service.grant_total_quota(1, 2, "grant", 200, "新用户赠送"))
    assert result.quota.quota_mode == "custom"
    assert result.quota.effective.daily_limit_tokens == 1000
    assert result.quota.effective.monthly_limit_tokens == 10000
    assert result.quota.effective.total_limit_tokens == 700
    adj = service.quota_repo.adjustments[-1]
    assert adj.action == "grant"
    assert adj.tokens == 200
    assert adj.detail == {
        "before_total_limit_tokens": 500,
        "after_total_limit_tokens": 700,
        "created_custom_policy": True,
    }
    assert result.adjustment_id == adj.id

    result2 = asyncio.run(service.grant_total_quota(1, 2, "recharge", 300, "充值"))
    assert result2.quota.effective.total_limit_tokens == 1000
    adj2 = service.quota_repo.adjustments[-1]
    assert adj2.action == "recharge"
    assert adj2.detail["created_custom_policy"] is False

    # 通用额度为不限制时拒绝赠送 / 充值
    service.quota_repo.user_policies[2].total_limit_tokens = None
    with pytest.raises(HTTPException) as exc:
        asyncio.run(service.grant_total_quota(1, 2, "grant", 100))
    assert exc.value.status_code == 400
    assert "无需赠送" in exc.value.detail
    with pytest.raises(HTTPException) as exc2:
        asyncio.run(service.grant_total_quota(1, 2, "recharge", 100))
    assert exc2.value.status_code == 400
    assert "无需充值" in exc2.value.detail

    # 用户不存在 404
    with pytest.raises(HTTPException) as exc3:
        asyncio.run(service.grant_total_quota(1, 999, "grant", 100))
    assert exc3.value.status_code == 404


def test_reset_usage_scopes_and_history_preserved() -> None:
    service, _ = _make_admin_service()
    _seed_admin_users(service)
    today = date.today()
    month = today.strftime("%Y-%m")
    service.quota_repo.usages[2] = SimpleNamespace(
        user_id=2,
        daily_used_tokens=10,
        daily_period=today,
        monthly_used_tokens=20,
        monthly_period=month,
        total_used_tokens=30,
    )
    service.quota_repo.logs = [SimpleNamespace(id=1, user_id=2, total_tokens=30)]

    result = asyncio.run(service.reset_usage(1, 2, "daily", "清今日"))
    row = service.quota_repo.usages[2]
    assert row.daily_used_tokens == 0
    assert row.monthly_used_tokens == 20
    assert row.total_used_tokens == 30
    adj = service.quota_repo.adjustments[-1]
    assert adj.action == "reset" and adj.scope == "daily" and adj.tokens == 10
    assert adj.detail["before"]["daily_used_tokens"] == 10
    assert adj.detail["after"]["daily_used_tokens"] == 0
    # 历史用量流水不删除
    assert len(service.quota_repo.logs) == 1
    assert result.quota.remaining.daily_remaining_tokens == 1000

    asyncio.run(service.reset_usage(1, 2, "monthly"))
    assert service.quota_repo.usages[2].monthly_used_tokens == 0
    asyncio.run(service.reset_usage(1, 2, "total"))
    assert service.quota_repo.usages[2].total_used_tokens == 0
    # all：重新塞入三项再全部清零
    row = service.quota_repo.usages[2]
    row.daily_used_tokens = 5
    row.monthly_used_tokens = 6
    row.total_used_tokens = 7
    asyncio.run(service.reset_usage(1, 2, "all"))
    assert (row.daily_used_tokens, row.monthly_used_tokens, row.total_used_tokens) == (
        0,
        0,
        0,
    )
    assert service.quota_repo.adjustments[-1].tokens == 18


def test_rollback_usage_rules() -> None:
    service, _ = _make_admin_service()
    _seed_admin_users(service)
    today = date.today()
    month = today.strftime("%Y-%m")
    service.quota_repo.usages[2] = SimpleNamespace(
        user_id=2,
        daily_used_tokens=50,
        daily_period=today,
        monthly_used_tokens=80,
        monthly_period=month,
        total_used_tokens=100,
    )
    service.quota_repo.logs = [
        SimpleNamespace(
            id=7,
            user_id=2,
            model_name="deepseek-chat",
            prompt_tokens=20,
            completion_tokens=10,
            total_tokens=30,
            stat_date=today,
            stat_month=month,
            is_rolled_back=False,
            rolled_back_at=None,
            rolled_back_by=None,
            created_at=datetime.now(),
            conversation_id=1,
            request_mode="stream",
            is_estimated=False,
        )
    ]

    result = asyncio.run(service.rollback_usage(1, 2, 7, "误扣回滚"))
    log = service.quota_repo.logs[0]
    row = service.quota_repo.usages[2]
    assert log.is_rolled_back is True
    assert log.rolled_back_by == 1
    assert row.daily_used_tokens == 20
    assert row.monthly_used_tokens == 50
    assert row.total_used_tokens == 70
    adj = service.quota_repo.adjustments[-1]
    assert adj.action == "rollback"
    assert adj.tokens == 30
    assert adj.target_usage_log_id == 7
    assert result.adjustment_id == adj.id

    # 重复回滚 400
    with pytest.raises(HTTPException) as exc:
        asyncio.run(service.rollback_usage(1, 2, 7))
    assert exc.value.status_code == 400
    assert exc.value.detail == "该用量记录已回滚"

    # 不存在 / 跨用户流水 404
    with pytest.raises(HTTPException) as exc2:
        asyncio.run(service.rollback_usage(1, 2, 999))
    assert exc2.value.status_code == 404
    with pytest.raises(HTTPException) as exc3:
        asyncio.run(service.rollback_usage(1, 3, 7))
    assert exc3.value.status_code == 404


# ---- 5. 对话模型解析顺序（不再回退 .env） --------------------------------


def test_resolve_chat_model_order_and_no_env_fallback(monkeypatch) -> None:
    personal = SimpleNamespace(
        base_url="https://personal", api_key_encrypted="enc:p", model_name="personal-model"
    )
    org_config = SimpleNamespace(
        base_url="https://org", api_key_encrypted="enc:o", model_name="org-model"
    )
    system_config = SimpleNamespace(
        base_url="https://sys", api_key_encrypted="enc:s", model_name="system-model"
    )

    created_clients: list[dict] = []

    class FakeChatClient:
        def __init__(self, base_url, api_key, model, stream_usage=True):
            created_clients.append(
                {"base_url": base_url, "api_key": api_key, "model": model}
            )

    monkeypatch.setattr(chat_service_module, "ChatClient", FakeChatClient)
    monkeypatch.setattr(chat_service_module, "decrypt_secret", lambda s: s[4:])

    def patch_repos(personal_cfg, org_cfg, sys_cfg):
        class _ModelRepo:
            def __init__(self, _db):
                self.personal = personal_cfg
                self.org_configs = {(2, 5): org_cfg} if org_cfg is not None else {}

            async def get_default(self, user_id, org_id=None):
                return self.org_configs.get((user_id, org_id)) if org_id is not None else self.personal

        class _SystemRepo:
            def __init__(self, _db):
                pass

            async def get(self):
                return sys_cfg

        monkeypatch.setattr(chat_service_module, "ModelConfigRepo", _ModelRepo)
        monkeypatch.setattr(chat_service_module, "SystemDefaultModelRepo", _SystemRepo)

    service = ChatService(FakeDb())

    # 个人默认优先于组织与系统
    patch_repos(personal, org_config, system_config)
    resolved = asyncio.run(service._resolve_chat_model(2, org_id=5))
    assert resolved.source == ModelSource.PERSONAL
    assert resolved.model_name == "personal-model"
    assert created_clients[-1]["api_key"] == "p"

    # 无个人配置：传 org_id 时用组织默认
    patch_repos(None, org_config, system_config)
    resolved = asyncio.run(service._resolve_chat_model(2, org_id=5))
    assert resolved.source == ModelSource.ORG
    assert resolved.model_name == "org-model"

    # 没有 org_id 时跳过组织配置，走系统默认
    resolved = asyncio.run(service._resolve_chat_model(2, org_id=None))
    assert resolved.source == ModelSource.SYSTEM_DEFAULT
    assert resolved.model_name == "system-model"
    assert created_clients[-1]["api_key"] == "s"

    # 都没有配置：即使 .env DEFAULT_LLM_* 有值也返回 400
    patch_repos(None, None, None)
    settings = chat_service_module.get_settings()
    monkeypatch.setattr(settings, "DEFAULT_LLM_API_KEY", "env-key")
    monkeypatch.setattr(settings, "DEFAULT_LLM_BASE_URL", "https://env")
    monkeypatch.setattr(settings, "DEFAULT_LLM_MODEL", "env-model")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(service._resolve_chat_model(2))
    assert exc.value.status_code == 400
    assert "模型配置" in exc.value.detail and "系统管理员" in exc.value.detail


def test_finalize_metering_respects_active_and_calls(monkeypatch) -> None:
    calls: list[dict] = []

    class FakeQuotaService:
        def __init__(self, _db):
            pass

        async def record_usage(self, **kwargs):
            calls.append(kwargs)

        async def snapshot(self, user_id):
            return QuotaSnapshot(
                daily_remaining=10,
                monthly_remaining=20,
                total_remaining=30,
                blocked=False,
            )

    monkeypatch.setattr(chat_service_module, "QuotaService", FakeQuotaService)
    service = ChatService(FakeDb())

    inactive = _RoundMeter(user_id=2, active=False, request_mode="sync")
    assert asyncio.run(service._finalize_metering(inactive, 1, "m")) is None
    assert calls == []

    active = _RoundMeter(user_id=2, active=True, request_mode="stream")
    # 本轮没有任何模型调用（例如纯拒答且未改写）：不记账
    assert asyncio.run(service._finalize_metering(active, 1, "m")) is None
    assert calls == []

    active.collector.add({"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7})
    snapshot = asyncio.run(service._finalize_metering(active, 9, "deepseek-chat"))
    assert snapshot is not None and snapshot.daily_remaining == 10
    assert len(calls) == 1
    assert calls[0]["user_id"] == 2
    assert calls[0]["conversation_id"] == 9
    assert calls[0]["mode"] == "stream"
    assert calls[0]["model_name"] == "deepseek-chat"


def test_chat_plain_meters_system_default_and_skips_personal(monkeypatch) -> None:
    recorded: list[dict] = []
    persisted: list[tuple] = []

    class FakeQuotaService:
        def __init__(self, _db):
            pass

        async def ensure_allowed(self, user_id, is_admin=False, model_source=None):
            return None

        async def record_usage(self, **kwargs):
            recorded.append(kwargs)

        async def snapshot(self, user_id):
            return QuotaSnapshot(
                daily_remaining=95,
                monthly_remaining=995,
                total_remaining=495,
                blocked=False,
            )

    monkeypatch.setattr(chat_service_module, "QuotaService", FakeQuotaService)

    class FakeChain:
        def __init__(self, reply: str) -> None:
            self.reply = reply

        async def ainvoke(self, _payload):
            return SimpleNamespace(
                content=self.reply,
                usage_metadata={
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "total_tokens": 15,
                },
            )

    async def run_case(source: ModelSource):
        service = ChatService(FakeDb())
        resolved = ResolvedChatModel(
            client=SimpleNamespace(), source=source, model_name="system-model"
        )

        async def fake_resolve(user_id, org_id=None):
            return resolved

        async def fake_precheck(user_id, resolved_model, mode):
            meter = _RoundMeter(
                user_id=user_id,
                active=resolved_model.source == ModelSource.SYSTEM_DEFAULT,
                request_mode=mode,
            )
            return meter

        async def fake_conversation(user_id, conversation_id, message):
            return SimpleNamespace(id=11)

        async def fake_history(user_id, conversation_id):
            return []

        async def fake_persist(*args):
            persisted.append(args)

        service._resolve_chat_model = fake_resolve  # type: ignore[method-assign]
        service._precheck_and_meter = fake_precheck  # type: ignore[method-assign]
        service._resolve_conversation = fake_conversation  # type: ignore[method-assign]
        service._load_history = fake_history  # type: ignore[method-assign]
        service._persist = fake_persist  # type: ignore[method-assign]
        service._build_chat_chain = lambda client, prompt, temperature=0.7: FakeChain(  # type: ignore[method-assign]
            "你好世界"
        )
        req = SimpleNamespace(
            message="你好",
            use_kb=False,
            conversation_id=None,
            org_id=None,
            kb_scope="personal",
            folder_id=None,
            use_web=False,
        )
        response = await service.chat(2, req)
        return response

    recorded.clear()
    persisted.clear()
    resp = asyncio.run(run_case(ModelSource.SYSTEM_DEFAULT))
    assert resp.conversation_id == 11
    assert resp.model_source == "system_default"
    assert resp.quota is not None and resp.quota.daily_remaining == 95
    assert len(recorded) == 1
    assert recorded[0]["user_id"] == 2
    assert recorded[0]["conversation_id"] == 11
    assert recorded[0]["mode"] == "sync"
    assert recorded[0]["model_name"] == "system-model"
    assert recorded[0]["usage"].total_tokens == 15
    assert len(persisted) == 1

    recorded.clear()
    persisted.clear()
    resp2 = asyncio.run(run_case(ModelSource.PERSONAL))
    assert resp2.model_source == "personal"
    assert resp2.quota is None
    assert recorded == []
    assert len(persisted) == 1


def test_plain_events_stream_metering_and_done_payload(monkeypatch) -> None:
    recorded: list[dict] = []
    persisted: list[tuple] = []

    class FakeQuotaService:
        def __init__(self, _db):
            pass

        async def record_usage(self, **kwargs):
            recorded.append(kwargs)

        async def snapshot(self, user_id):
            return QuotaSnapshot(
                daily_remaining=90,
                monthly_remaining=990,
                total_remaining=490,
                blocked=False,
            )

    monkeypatch.setattr(chat_service_module, "QuotaService", FakeQuotaService)

    class FakeStreamChain:
        async def astream(self, _payload):
            yield SimpleNamespace(content="你", usage_metadata=None)
            yield SimpleNamespace(content="好", usage_metadata=None)

    service = ChatService(FakeDb())
    resolved = ResolvedChatModel(
        client=SimpleNamespace(), source=ModelSource.SYSTEM_DEFAULT, model_name="system-model"
    )
    meter = _RoundMeter(user_id=2, active=True, request_mode="stream")
    conversation = SimpleNamespace(id=21)

    async def fake_persist(*args):
        persisted.append(args)

    service._persist = fake_persist  # type: ignore[method-assign]
    service._build_chat_chain = lambda client, prompt, temperature=0.7: FakeStreamChain()  # type: ignore[method-assign]

    req = SimpleNamespace(message="你好", conversation_id=None)

    async def collect():
        events = []
        async for event in service._plain_events(
            2, req, conversation, resolved, [], meter
        ):
            events.append(event)
        return events

    events = asyncio.run(collect())
    types = [e["type"] for e in events]
    assert types[0] == "status" and types[-1] == "done"
    assert "token" in types
    done = events[-1]["data"]
    assert done["conversation_id"] == 21
    assert done["model_source"] == "system_default"
    assert done["quota"]["daily_remaining"] == 90
    assert len(recorded) == 1
    # 无真实 usage：按估算记账（输入 "你好" 2 tokens，输出 "你好" 2 tokens；含系统提示词故 >= 4）
    assert recorded[0]["usage"].is_estimated is True
    assert recorded[0]["usage"].total_tokens >= 4
    assert meter.committed is True
    assert len(persisted) == 1


# ---- 6. 权限：管理端接口需要 super_admin，未登录 401 --------------------


def test_permissions_for_default_model_routes() -> None:
    from main import app
    from app.runtime.deps import get_current_user

    async def _normal_user() -> UserResponse:
        return UserResponse(
            id=2,
            email="u@example.com",
            nickname="u",
            role=UserRole.USER,
            created_at=datetime.now(),
        )

    app.dependency_overrides[get_current_user] = _normal_user
    try:
        with TestClient(app) as client:
            assert client.get("/admin/default-model").status_code == 403
            assert client.delete("/admin/default-model").status_code == 403
            assert client.post("/admin/default-model/user-quotas/2/grant", json={"tokens": 1}).status_code == 403
            assert client.post("/admin/default-model/user-quotas/2/reset-usage", json={"scope": "all"}).status_code == 403
            assert client.post("/admin/default-model/user-quotas/2/usage-logs/1/rollback", json={}).status_code == 403
            assert client.get("/admin/default-model/user-quotas/2/usage-logs").status_code == 403
            assert client.get("/admin/default-model/user-quotas/2/adjustments").status_code == 403
    finally:
        app.dependency_overrides.clear()

    # 未登录访问用户端状态接口返回 401
    with TestClient(app) as client:
        assert client.get("/default-model/status").status_code == 401
