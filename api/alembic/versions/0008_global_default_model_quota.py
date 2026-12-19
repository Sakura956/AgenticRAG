"""全局默认大模型配置与用户用量配额

新增 6 张表：system_default_models / system_quota_policies / user_quota_policies /
model_usage_logs / user_quota_usages / quota_adjustment_logs，
并预置全局默认额度策略行（id=1，三项限额初始均为 0，表示默认禁止普通用户使用）。

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-19
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建默认模型与配额相关的 6 张表，并写入初始全局额度策略行。"""
    # ---- system_default_models 全局默认大模型（单行） --------------------
    op.create_table(
        "system_default_models",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("base_url", sa.String(length=512), nullable=False),
        sa.Column("model_name", sa.String(length=255), nullable=False),
        sa.Column("api_key_encrypted", sa.String(length=1024), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # ---- system_quota_policies 全局默认额度策略（单行） ------------------
    op.create_table(
        "system_quota_policies",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("daily_limit_tokens", sa.BigInteger(), nullable=True),
        sa.Column("monthly_limit_tokens", sa.BigInteger(), nullable=True),
        sa.Column("total_limit_tokens", sa.BigInteger(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    # 预置全局策略行：三项初始均为 0，只有管理员设置额度后普通用户才有额度
    system_policy_table = sa.table(
        "system_quota_policies",
        sa.column("id", sa.Integer),
        sa.column("daily_limit_tokens", sa.BigInteger),
        sa.column("monthly_limit_tokens", sa.BigInteger),
        sa.column("total_limit_tokens", sa.BigInteger),
    )
    op.bulk_insert(
        system_policy_table,
        [
            {
                "id": 1,
                "daily_limit_tokens": 0,
                "monthly_limit_tokens": 0,
                "total_limit_tokens": 0,
            }
        ],
    )

    # ---- user_quota_policies 用户自定义额度 ------------------------------
    op.create_table(
        "user_quota_policies",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("daily_limit_tokens", sa.BigInteger(), nullable=True),
        sa.Column("monthly_limit_tokens", sa.BigInteger(), nullable=True),
        sa.Column("total_limit_tokens", sa.BigInteger(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_user_quota_policies_user",
        "user_quota_policies",
        ["user_id"],
        unique=True,
    )

    # ---- model_usage_logs 默认模型用量流水 -------------------------------
    op.create_table(
        "model_usage_logs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "user_id", sa.Integer(), nullable=False
        ),
        sa.Column(
            "model_source",
            sa.String(length=32),
            server_default="system_default",
            nullable=False,
        ),
        sa.Column("model_name", sa.String(length=255), nullable=True),
        sa.Column("conversation_id", sa.Integer(), nullable=True),
        sa.Column("request_mode", sa.String(length=16), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("completion_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("total_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_estimated", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("stat_date", sa.Date(), nullable=False),
        sa.Column("stat_month", sa.String(length=7), nullable=False),
        sa.Column("is_rolled_back", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("rolled_back_at", sa.DateTime(), nullable=True),
        sa.Column("rolled_back_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_usage_user_date", "model_usage_logs", ["user_id", "stat_date"])
    op.create_index("ix_usage_user_month", "model_usage_logs", ["user_id", "stat_month"])
    op.create_index("ix_usage_created_at", "model_usage_logs", ["created_at"])
    op.create_index(
        "ix_usage_user_rolled", "model_usage_logs", ["user_id", "is_rolled_back"]
    )

    # ---- user_quota_usages 用户已用量计数器 ------------------------------
    op.create_table(
        "user_quota_usages",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("daily_used_tokens", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("daily_period", sa.Date(), nullable=True),
        sa.Column("monthly_used_tokens", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("monthly_period", sa.String(length=7), nullable=True),
        sa.Column("total_used_tokens", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
    )

    # ---- quota_adjustment_logs 额度调整流水 ------------------------------
    op.create_table(
        "quota_adjustment_logs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("operator_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("tokens", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("target_usage_log_id", sa.BigInteger(), nullable=True),
        sa.Column("scope", sa.String(length=20), nullable=True),
        sa.Column("remark", sa.String(length=255), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_adjust_user_created", "quota_adjustment_logs", ["user_id", "created_at"]
    )
    op.create_index(
        "ix_adjust_operator_created",
        "quota_adjustment_logs",
        ["operator_id", "created_at"],
    )
    op.create_index(
        "ix_adjust_action_created", "quota_adjustment_logs", ["action", "created_at"]
    )


def downgrade() -> None:
    """回滚：逆序删除新增的 6 张表。"""
    op.drop_table("quota_adjustment_logs")
    op.drop_table("user_quota_usages")
    op.drop_table("model_usage_logs")
    op.drop_table("user_quota_policies")
    op.drop_table("system_quota_policies")
    op.drop_table("system_default_models")
