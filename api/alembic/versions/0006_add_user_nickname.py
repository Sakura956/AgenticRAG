"""用户昵称字段：用于组织成员与文档上传者展示

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """新增 users.nickname 字段，并为存量用户回填邮箱前缀。"""
    op.add_column(
        "users",
        sa.Column("nickname", sa.String(length=50), server_default="", nullable=False),
    )
    # 存量用户暂无昵称，统一回填为邮箱 @ 前缀
    op.execute(
        "UPDATE users SET nickname = SUBSTRING_INDEX(email, '@', 1) WHERE nickname = ''"
    )


def downgrade() -> None:
    """回滚：删除昵称字段。"""
    op.drop_column("users", "nickname")
