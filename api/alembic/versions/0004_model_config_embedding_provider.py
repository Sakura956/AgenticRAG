"""model_configs 增加独立的 embedding 提供方字段

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-02
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """为 model_configs 增加 embedding_base_url / embedding_api_key_encrypted。"""
    op.add_column(
        "model_configs",
        sa.Column("embedding_base_url", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "model_configs",
        sa.Column("embedding_api_key_encrypted", sa.String(length=1024), nullable=True),
    )


def downgrade() -> None:
    """回滚：删除新增的两列。"""
    op.drop_column("model_configs", "embedding_api_key_encrypted")
    op.drop_column("model_configs", "embedding_base_url")
