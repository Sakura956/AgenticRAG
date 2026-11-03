"""创建知识库相关表：folders / documents / doc_chunks / doc_index_records

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建文件夹 / 文档 / 切片 / 入库记录四张表（阶段 2）。"""
    # ---- folders 文件夹表 ----------------------------------------------
    op.create_table(
        "folders",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_folders_user_id", "folders", ["user_id"], unique=False)

    # ---- documents 文档表 ----------------------------------------------
    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("folder_id", sa.Integer(), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("file_ext", sa.String(length=10), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("file_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("parse_status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("indexed_at", sa.DateTime(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), server_default="0", nullable=False),
        # 生成列：未删除时等于 file_hash，软删后为 NULL，配合部分唯一索引实现软删后重传
        sa.Column(
            "active_file_hash",
            sa.String(length=64),
            sa.Computed("CASE WHEN is_deleted = 0 THEN file_hash ELSE NULL END", persisted=True),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_documents_user_active_hash",
        "documents",
        ["user_id", "active_file_hash"],
        unique=True,
    )
    op.create_index(
        "ix_documents_user_folder", "documents", ["user_id", "folder_id"], unique=False
    )

    # ---- doc_chunks 文档切片表 ------------------------------------------
    op.create_table(
        "doc_chunks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("folder_id", sa.Integer(), nullable=True),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("chunk_hash", sa.String(length=64), nullable=False),
        sa.Column("sheet_name", sa.String(length=255), nullable=True),
        sa.Column("heading", sa.String(length=512), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_doc_chunks_user_folder", "doc_chunks", ["user_id", "folder_id"], unique=False
    )
    op.create_index(
        "ix_doc_chunks_document", "doc_chunks", ["document_id"], unique=False
    )

    # ---- doc_index_records 入库记录表 ------------------------------------
    op.create_table(
        "doc_index_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("chunk_hash", sa.String(length=64), nullable=False),
        sa.Column("chroma_id", sa.String(length=255), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_doc_index_document_hash",
        "doc_index_records",
        ["document_id", "chunk_hash"],
        unique=True,
    )


def downgrade() -> None:
    """回滚：按依赖顺序逆序删除表。"""
    op.drop_table("doc_index_records")
    op.drop_table("doc_chunks")
    op.drop_table("documents")
    op.drop_table("folders")