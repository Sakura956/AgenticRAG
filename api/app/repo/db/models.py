"""ORM 模型定义（阶段 1 建 users / model_configs；阶段 2 建 folders / documents / doc_chunks / doc_index_records；阶段 3 建 conversations / chat_messages）。

通用约定（见 PROJECT_PLAN.md 第四节）：
- 所有表统一带 created_at / updated_at。
- 软删除用 is_deleted，值为 False（0，正常）/ True（1，已删除）。
- 删除一律 UPDATE ... SET is_deleted = 1，查询默认过滤 is_deleted = 0。
"""
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    Date,
    DateTime,
    Index,
    Integer,
    JSON,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.repo.db.database import Base
from app.types.document import DocumentStatus


class TimestampMixin:
    """通用时间戳字段的混入类，供各表复用。"""

    # 创建时间：由数据库服务器在插入时生成默认值
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    # 更新时间：插入时取当前时间，行被更新时自动刷新
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class User(Base, TimestampMixin):
    """用户表。"""

    __tablename__ = "users"
    __table_args__ = (
        # 管理后台按平台角色筛选
        Index("ix_users_role", "role"),
        # 管理后台按注册时间排序 / 统计近期新增
        Index("ix_users_created_at", "created_at"),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 登录邮箱（全局唯一）
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    # 用户昵称（用于组织成员 / 文档上传者展示，缺省取邮箱前缀）
    nickname: Mapped[str] = mapped_column(
        String(50), default="", server_default="", nullable=False
    )
    # 密码哈希（bcrypt）
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # 平台级角色：user 普通用户 / super_admin 系统超级管理员
    role: Mapped[str] = mapped_column(
        String(20), default="user", server_default="user", nullable=False
    )
    # 最近一次登录成功时间（存量用户为 NULL）
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 软删除标记
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )


class Organization(Base, TimestampMixin):
    """组织表：一个组织即一个团队租户。"""

    __tablename__ = "organizations"

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 组织名称（不要求全局唯一）
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # 租户管理员（创建者）user_id
    owner_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # 软删除标记（解散组织）
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )


class OrganizationMember(Base, TimestampMixin):
    """组织成员表：记录用户在组织中的角色与状态。"""

    __tablename__ = "organization_members"
    __table_args__ = (
        # 同一用户在一个组织只有一条成员记录
        Index("uq_org_members_org_user", "org_id", "user_id", unique=True),
        # 登录后查询「我加入了哪些组织」
        Index("ix_org_members_user_status", "user_id", "status"),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 所属组织 id
    org_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 成员用户 id
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 角色：owner / member
    role: Mapped[str] = mapped_column(String(20), default="member", nullable=False)
    # 状态：active / removed
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    # 加入时间
    joined_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class OrganizationInvite(Base, TimestampMixin):
    """组织邀请表：只面向已注册用户的站内邀请（无 token / 无邮件）。"""

    __tablename__ = "organization_invites"
    __table_args__ = (
        # 按组织查邀请列表
        Index("ix_org_invites_org_status", "org_id", "status"),
        # 按被邀请人查邀请
        Index("ix_org_invites_invitee_status", "invitee_user_id", "status"),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 被邀请加入的组织
    org_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 邀请人（owner）user_id
    inviter_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 被邀请的已注册用户 id
    invitee_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 加入后的角色（本期固定 member）
    role: Mapped[str] = mapped_column(String(20), default="member", nullable=False)
    # 状态：pending / accepted / rejected / revoked / expired
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", nullable=False
    )
    # 过期时间（默认 7 天）
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # 被邀请人同意 / 拒绝时间
    responded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Notification(Base, TimestampMixin):
    """站内通知表：通用通知基础设施，按 user_id 隔离。"""

    __tablename__ = "notifications"
    __table_args__ = (
        # 按用户 + 已读状态查列表 / 未读数
        Index("ix_notifications_user_read", "user_id", "is_read", "created_at"),
        # 按用户 + 类型查询
        Index("ix_notifications_user_type", "user_id", "type", "created_at"),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 接收通知的用户 id
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 通知类型：org_invite / system_announcement
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    # 通知标题
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    # 通知正文（纯文本）
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 类型相关结构化数据
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 关联业务记录 id（如 org_invite 对应邀请 id），便于处理时回写通知
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 是否已读
    is_read: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    # 已读时间
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 软删除标记
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )


class ModelConfig(Base, TimestampMixin):
    """模型配置表：个人或组织可配置多套，其中一套为默认。"""

    __tablename__ = "model_configs"

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 所属用户 id（个人配置为所有者；组织配置为创建者）
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # 归属组织 id：NULL 表示个人配置
    org_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 配置标签 / 名称
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    # OpenAI 兼容接口地址
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    # 加密后的 API Key（Fernet），永不落明文
    api_key_encrypted: Mapped[str] = mapped_column(String(1024), nullable=False)
    # Chat 模型名
    model_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Embedding 模型名（可空）
    embedding_model_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Embedding 接口地址（可空，为空时复用 base_url）
    embedding_base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # 加密后的 Embedding API Key（可空，为空时复用 api_key_encrypted）
    embedding_api_key_encrypted: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # 是否默认配置
    is_default: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    # 软删除标记
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )


class Folder(Base, TimestampMixin):
    """文件夹表：知识库目录结构，description 参与检索上下文注入。"""

    __tablename__ = "folders"

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 创建者 user_id（个人空间即所有者）
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # 归属组织 id：NULL 表示个人文件夹
    org_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 文件夹名称
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # 描述（可空，检索时拼入上下文）
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 软删除标记
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )


class Document(Base, TimestampMixin):
    """文档表：原始文件元数据 + 解析/入库状态。"""

    __tablename__ = "documents"
    __table_args__ = (
        # 部分唯一索引：scope_key 区分个人 / 组织范围，active_file_hash 软删后为 NULL，
        # 从而允许「软删后重新上传同一文件」且个人与组织去重互不影响
        Index(
            "uq_documents_scope_active_hash",
            "scope_key",
            "active_file_hash",
            unique=True,
        ),
        # 按用户 + 文件夹查询文档列表
        Index("ix_documents_user_folder", "user_id", "folder_id"),
        # 按组织 + 文件夹查询组织文档
        Index("ix_documents_org_folder", "org_id", "folder_id"),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 创建者 / 上传者 user_id
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 归属组织 id：NULL 表示个人文档
    org_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 所属文件夹 id（可空，表示根目录）
    folder_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 原始文件名
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # 扩展名（含点，小写）
    file_ext: Mapped[str] = mapped_column(String(10), nullable=False)
    # 文件大小（字节）
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # SHA-256 十六进制（64 字符），用于文件级去重
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # 物理存储路径
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    # 解析 / 入库状态：pending / processing / indexed / failed
    parse_status: Mapped[str] = mapped_column(
        String(20),
        default=DocumentStatus.PENDING.value,
        server_default=DocumentStatus.PENDING.value,
        nullable=False,
    )
    # 切分后的 chunk 数量
    chunk_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # 入库完成时间
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 软删除标记
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    # 生成列：未删除时等于 file_hash，软删后为 NULL（配合上面的部分唯一索引）
    active_file_hash: Mapped[str | None] = mapped_column(
        String(64),
        Computed("CASE WHEN is_deleted = 0 THEN file_hash ELSE NULL END", persisted=True),
        nullable=True,
    )
    # 生成列：范围键（u:user_id 或 o:org_id），用于个人 / 组织范围内的文件去重
    scope_key: Mapped[str | None] = mapped_column(
        String(64),
        Computed(
            "CASE WHEN org_id IS NULL THEN CONCAT('u:', user_id) "
            "ELSE CONCAT('o:', org_id) END",
            persisted=True,
        ),
        nullable=True,
    )


class DocChunk(Base, TimestampMixin):
    """文档切片表：chunk 文本写 MySQL，供 BM25 与引用溯源；向量写 Chroma。"""

    __tablename__ = "doc_chunks"
    __table_args__ = (
        # BM25 按用户 + 文件夹加载
        Index("ix_doc_chunks_user_folder", "user_id", "folder_id"),
        # BM25 按组织 + 文件夹加载
        Index("ix_doc_chunks_org_folder", "org_id", "folder_id"),
        # 删除 / 溯源按文档查
        Index("ix_doc_chunks_document", "document_id"),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 所属文档 id
    document_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 上传者 / 创建者 user_id（冗余）
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 归属组织 id：NULL 表示个人切片
    org_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 所属文件夹 id（冗余，按文件夹检索）
    folder_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # chunk 在文档内的序号
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    # chunk 文本（与 Chroma 同步写一份）
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # chunk 哈希（与 doc_index_records 对应）
    chunk_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # 来源 sheet 名（Excel 专有）
    sheet_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 来源标题层级（Markdown 专有）
    heading: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # 软删除标记
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )


class DocIndexRecord(Base, TimestampMixin):
    """入库记录表：chunk 级幂等去重 + Chroma 向量 id 回填。"""

    __tablename__ = "doc_index_records"
    __table_args__ = (
        # chunk 级幂等去重：同一文档内 chunk_hash 唯一
        Index("uq_doc_index_document_hash", "document_id", "chunk_hash", unique=True),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 所属文档 id
    document_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 单个 chunk 的哈希
    chunk_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # Chroma 中的向量 id
    chroma_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 软删除标记
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )


class Conversation(Base, TimestampMixin):
    """会话表：一个对话线程，挂载某个用户名下。"""

    __tablename__ = "conversations"

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 所属用户 id（多租户隔离关键字段）
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # 会话标题
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    # 软删除标记
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )


class ChatMessage(Base, TimestampMixin):
    """消息表：对话历史，供多轮记忆读取，兼容 LangChain 的 SQLChatMessageHistory 结构。"""

    __tablename__ = "chat_messages"
    __table_args__ = (
        # 按会话 + 用户查询（多租户过滤）
        Index("ix_chat_messages_conversation_user", "conversation_id", "user_id"),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 所属会话 id
    conversation_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 所属用户 id（冗余，多租户过滤）
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 消息角色：human / ai / system
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    # 消息内容
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 引用溯源快照（阶段 4 起使用，阶段 3 为 NULL）
    sources: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 软删除标记
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )


class SystemDefaultModel(Base, TimestampMixin):
    """系统全局默认大模型配置（单行表，固定 id=1）。

    管理员在后台「默认模型与额度」页维护；api_key 加密存储，接口只返回脱敏值。
    """

    __tablename__ = "system_default_models"

    # 主键固定为 1（单行配置）
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # OpenAI 兼容接口地址
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    # Chat 模型名
    model_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Fernet 加密后的 API Key，永不落明文
    api_key_encrypted: Mapped[str] = mapped_column(String(1024), nullable=False)
    # 最后修改的管理员 user_id
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SystemQuotaPolicy(Base, TimestampMixin):
    """全局默认额度策略（单行表，固定 id=1）。

    三项初始值均为 0：默认禁止普通用户使用系统默认模型，只有管理员设置后才能使用。
    """

    __tablename__ = "system_quota_policies"

    # 主键固定为 1（单行配置）
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 每日限额：NULL 表示不限制
    daily_limit_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # 每月限额：NULL 表示不限制
    monthly_limit_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # 通用总额度：NULL 表示不限制
    total_limit_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # 最后修改的管理员 user_id
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class UserQuotaPolicy(Base, TimestampMixin):
    """用户自定义额度：行存在即整体覆盖全局默认策略，删除即恢复跟随全局。"""

    __tablename__ = "user_quota_policies"
    __table_args__ = (
        # 每个用户最多一条自定义额度策略
        Index("uq_user_quota_policies_user", "user_id", unique=True),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 用户 id
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 自定义每日限额：NULL 表示不限制
    daily_limit_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # 自定义每月限额：NULL 表示不限制
    monthly_limit_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # 自定义通用总额度：NULL 表示不限制
    total_limit_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # 最后修改的管理员 user_id
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ModelUsageLog(Base):
    """默认模型用量流水：每轮实际消耗系统默认模型的 token 明细。"""

    __tablename__ = "model_usage_logs"
    __table_args__ = (
        # 后台按日期查询用量流水
        Index("ix_usage_user_date", "user_id", "stat_date"),
        # 后台按月查询用量流水
        Index("ix_usage_user_month", "user_id", "stat_month"),
        # 后台排查 / 未来按时间报表
        Index("ix_usage_created_at", "created_at"),
        # 后台按用户筛选未回滚流水
        Index("ix_usage_user_rolled", "user_id", "is_rolled_back"),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # 消费用户 id
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 模型来源（本期固定 system_default，预留未来其他来源）
    model_source: Mapped[str] = mapped_column(
        String(32), default="system_default", server_default="system_default", nullable=False
    )
    # 当次使用的模型名（便于排查）
    model_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 关联会话 id（若已创建）
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 请求模式：stream / sync
    request_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    # 输入 token 合计
    prompt_tokens: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # 输出 token 合计
    completion_tokens: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # 合计 token
    total_tokens: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # 是否包含兜底估算值
    is_estimated: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    # 记账日期（Asia/Shanghai）
    stat_date: Mapped[date] = mapped_column(Date, nullable=False)
    # 记账月份 YYYY-MM（Asia/Shanghai）
    stat_month: Mapped[str] = mapped_column(String(7), nullable=False)
    # 是否已被管理员回滚
    is_rolled_back: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    # 回滚时间
    rolled_back_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 执行回滚的管理员 user_id
    rolled_back_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 记账时间
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class UserQuotaUsage(Base, TimestampMixin):
    """用户已用量计数器：按用户一行，额度校验与展示的实时数据源。"""

    __tablename__ = "user_quota_usages"

    # 用户 id（主键，每用户一行）
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 当前统计日已用 token
    daily_used_tokens: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    # 该日用量所属日期（Asia/Shanghai）
    daily_period: Mapped[date | None] = mapped_column(Date, nullable=True)
    # 当前统计月已用 token
    monthly_used_tokens: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    # 该月用量所属月份 YYYY-MM
    monthly_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    # 累计已用 token
    total_used_tokens: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )


class QuotaAdjustmentLog(Base):
    """额度调整流水 / 审计：赠送 / 充值 / 清零 / 回滚均写入，仅追加不可改删。"""

    __tablename__ = "quota_adjustment_logs"
    __table_args__ = (
        # 按用户查调整记录
        Index("ix_adjust_user_created", "user_id", "created_at"),
        # 按管理员审计
        Index("ix_adjust_operator_created", "operator_id", "created_at"),
        # 按操作类型统计
        Index("ix_adjust_action_created", "action", "created_at"),
    )

    # 主键，自增
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # 被操作用户 id
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 执行操作的管理员 user_id
    operator_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # 操作类型：grant 赠送 / recharge 充值 / reset 清零 / rollback 回滚
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    # 本次涉及的 token 数量
    tokens: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    # 回滚操作对应的 model_usage_logs.id
    target_usage_log_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # 清零范围：daily / monthly / total / all
    scope: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # 管理员备注
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 操作前后快照
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 操作时间
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )