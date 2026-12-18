"""组织多租户升级：组织 / 成员 / 邀请 / 通知表，以及知识库 scope 字段

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建组织多租户相关表与字段。"""
    # ---- organizations 组织表 ------------------------------------------
    op.create_table(
        "organizations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_organizations_owner_id", "organizations", ["owner_id"], unique=False)

    # ---- organization_members 组织成员表 --------------------------------
    op.create_table(
        "organization_members",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("joined_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_org_members_org_user",
        "organization_members",
        ["org_id", "user_id"],
        unique=True,
    )
    op.create_index(
        "ix_org_members_user_status",
        "organization_members",
        ["user_id", "status"],
        unique=False,
    )

    # ---- organization_invites 组织邀请表 --------------------------------
    op.create_table(
        "organization_invites",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("inviter_id", sa.Integer(), nullable=False),
        sa.Column("invitee_user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("responded_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_org_invites_org_status",
        "organization_invites",
        ["org_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_org_invites_invitee_status",
        "organization_invites",
        ["invitee_user_id", "status"],
        unique=False,
    )

    # ---- notifications 站内通知表 ---------------------------------------
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("ref_id", sa.Integer(), nullable=True),
        sa.Column("is_read", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_notifications_user_read",
        "notifications",
        ["user_id", "is_read", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_notifications_user_type",
        "notifications",
        ["user_id", "type", "created_at"],
        unique=False,
    )

    # ---- 既有表增加 org_id ----------------------------------------------
    op.add_column("folders", sa.Column("org_id", sa.Integer(), nullable=True))
    op.create_index("ix_folders_org_id", "folders", ["org_id"], unique=False)

    op.add_column("model_configs", sa.Column("org_id", sa.Integer(), nullable=True))
    op.create_index("ix_model_configs_org_id", "model_configs", ["org_id"], unique=False)

    op.add_column("documents", sa.Column("org_id", sa.Integer(), nullable=True))
    op.create_index("ix_documents_org_id", "documents", ["org_id"], unique=False)
    op.create_index(
        "ix_documents_org_folder", "documents", ["org_id", "folder_id"], unique=False
    )
    # 去重唯一索引改为按 scope 维度：新增生成列 scope_key，替换旧唯一索引
    op.add_column(
        "documents",
        sa.Column(
            "scope_key",
            sa.String(length=64),
            sa.Computed(
                "CASE WHEN org_id IS NULL THEN CONCAT('u:', user_id) "
                "ELSE CONCAT('o:', org_id) END",
                persisted=True,
            ),
            nullable=True,
        ),
    )
    op.drop_index("uq_documents_user_active_hash", table_name="documents")
    op.create_index(
        "uq_documents_scope_active_hash",
        "documents",
        ["scope_key", "active_file_hash"],
        unique=True,
    )

    op.add_column("doc_chunks", sa.Column("org_id", sa.Integer(), nullable=True))
    op.create_index(
        "ix_doc_chunks_org_folder",
        "doc_chunks",
        ["org_id", "folder_id"],
        unique=False,
    )


def downgrade() -> None:
    """回滚：删除新增字段与表，恢复旧唯一索引。"""
    op.drop_index("ix_doc_chunks_org_folder", table_name="doc_chunks")
    op.drop_column("doc_chunks", "org_id")

    op.drop_index("uq_documents_scope_active_hash", table_name="documents")
    op.create_index(
        "uq_documents_user_active_hash",
        "documents",
        ["user_id", "active_file_hash"],
        unique=True,
    )
    op.drop_column("documents", "scope_key")
    op.drop_index("ix_documents_org_folder", table_name="documents")
    op.drop_index("ix_documents_org_id", table_name="documents")
    op.drop_column("documents", "org_id")

    op.drop_index("ix_model_configs_org_id", table_name="model_configs")
    op.drop_column("model_configs", "org_id")

    op.drop_index("ix_folders_org_id", table_name="folders")
    op.drop_column("folders", "org_id")

    op.drop_table("notifications")
    op.drop_table("organization_invites")
    op.drop_table("organization_members")
    op.drop_table("organizations")
