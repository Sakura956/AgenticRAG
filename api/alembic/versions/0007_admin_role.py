"""系统管理后台：users 增加平台角色 role 与最近登录时间 last_login_at

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """新增平台角色与最近登录时间字段及索引，存量用户默认 role='user'。"""
    op.add_column(
        "users",
        sa.Column(
            "role", sa.String(length=20), server_default="user", nullable=False
        ),
    )
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(), nullable=True))
    op.create_index("ix_users_role", "users", ["role"], unique=False)
    op.create_index("ix_users_created_at", "users", ["created_at"], unique=False)


def downgrade() -> None:
    """回滚：删除索引与新增字段。"""
    op.drop_index("ix_users_created_at", table_name="users")
    op.drop_index("ix_users_role", table_name="users")
    op.drop_column("users", "last_login_at")
    op.drop_column("users", "role")
