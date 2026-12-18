"""系统管理后台数据访问层：跨表聚合查询（只读），不包含业务规则。

所有查询都显式过滤软删除数据（组织列表 / 详情可通过参数查看已解散组织），
不查询任何敏感字段（password_hash、api_key_encrypted 等）。
"""
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.db.models import (
    ChatMessage,
    Conversation,
    DocChunk,
    Document,
    Folder,
    ModelConfig,
    Organization,
    OrganizationMember,
    User,
)
from app.types.auth import UserRole


def escape_like(keyword: str) -> str:
    """转义 LIKE 通配符，避免用户输入的 % / _ / \\ 变成通配符。"""
    return (
        keyword.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


class AdminRepo:
    """管理后台的跨表统计与列表查询。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ---- 通用计数辅助 ----------------------------------------------------

    async def _count(self, model: type, *conditions: object) -> int:
        """统计满足条件的行数。"""
        stmt = select(func.count()).select_from(model)
        if conditions:
            stmt = stmt.where(*conditions)
        return int((await self.db.execute(stmt)).scalar_one())

    # ---- 概览统计 --------------------------------------------------------

    async def count_users(self, include_deleted: bool = False) -> int:
        """用户总数。"""
        conditions = () if include_deleted else (User.is_deleted.is_(False),)
        return await self._count(User, *conditions)

    async def count_users_created_since(self, since) -> int:
        """某时间点之后注册的未删除用户数。"""
        return await self._count(
            User, User.is_deleted.is_(False), User.created_at >= since
        )

    async def count_admins(self) -> int:
        """系统管理员数量。"""
        return await self._count(
            User,
            User.is_deleted.is_(False),
            User.role == UserRole.SUPER_ADMIN.value,
        )

    async def count_orgs(self, include_deleted: bool = False) -> int:
        """组织总数。"""
        conditions = () if include_deleted else (Organization.is_deleted.is_(False),)
        return await self._count(Organization, *conditions)

    async def count_deleted_orgs(self) -> int:
        """已解散组织数。"""
        return await self._count(Organization, Organization.is_deleted.is_(True))

    async def count_documents(self) -> int:
        """未删除文档总数。"""
        return await self._count(Document, Document.is_deleted.is_(False))

    async def count_indexed_documents(self) -> int:
        """未删除且已入库文档数。"""
        return await self._count(
            Document,
            Document.is_deleted.is_(False),
            Document.parse_status == "indexed",
        )

    async def count_chunks(self) -> int:
        """未删除切片总数。"""
        return await self._count(DocChunk, DocChunk.is_deleted.is_(False))

    async def count_conversations(self) -> int:
        """未删除会话总数。"""
        return await self._count(Conversation, Conversation.is_deleted.is_(False))

    async def count_messages(self) -> int:
        """未删除消息总数。"""
        return await self._count(ChatMessage, ChatMessage.is_deleted.is_(False))

    async def count_model_configs(self) -> int:
        """未删除模型配置总数（只统计条数，不读取密钥）。"""
        return await self._count(ModelConfig, ModelConfig.is_deleted.is_(False))

    # ---- 用户列表 / 详情 -------------------------------------------------

    def _user_filters(
        self,
        keyword: str,
        role: UserRole | None,
        include_deleted: bool,
    ) -> list:
        """构造用户列表的过滤条件。"""
        conditions = []
        if not include_deleted:
            conditions.append(User.is_deleted.is_(False))
        if role is not None:
            conditions.append(User.role == role.value)
        kw = keyword.strip()
        if kw:
            pattern = f"%{escape_like(kw)}%"
            conditions.append(
                or_(
                    User.email.like(pattern, escape="\\"),
                    User.nickname.like(pattern, escape="\\"),
                )
            )
        return conditions

    async def list_users(
        self,
        page: int,
        page_size: int,
        keyword: str = "",
        role: UserRole | None = None,
        include_deleted: bool = False,
    ) -> tuple[list[dict], int]:
        """分页查询用户列表，并附带组织数与文档数聚合。"""
        # 有效组织成员数（成员 active 且组织未解散）
        org_count_sq = (
            select(
                OrganizationMember.user_id.label("user_id"),
                func.count().label("cnt"),
            )
            .join(Organization, Organization.id == OrganizationMember.org_id)
            .where(
                OrganizationMember.status == "active",
                Organization.is_deleted.is_(False),
            )
            .group_by(OrganizationMember.user_id)
            .subquery()
        )
        # 创建的组织数（未解散）
        owned_org_sq = (
            select(
                Organization.owner_id.label("user_id"),
                func.count().label("cnt"),
            )
            .where(Organization.is_deleted.is_(False))
            .group_by(Organization.owner_id)
            .subquery()
        )
        # 上传文档数（未删除）
        doc_count_sq = (
            select(
                Document.user_id.label("user_id"),
                func.count().label("cnt"),
            )
            .where(Document.is_deleted.is_(False))
            .group_by(Document.user_id)
            .subquery()
        )

        stmt = (
            select(
                User,
                func.coalesce(org_count_sq.c.cnt, 0).label("org_count"),
                func.coalesce(owned_org_sq.c.cnt, 0).label("owned_org_count"),
                func.coalesce(doc_count_sq.c.cnt, 0).label("document_count"),
            )
            .outerjoin(org_count_sq, org_count_sq.c.user_id == User.id)
            .outerjoin(owned_org_sq, owned_org_sq.c.user_id == User.id)
            .outerjoin(doc_count_sq, doc_count_sq.c.user_id == User.id)
        )
        conditions = self._user_filters(keyword, role, include_deleted)
        if conditions:
            stmt = stmt.where(*conditions)
        stmt = (
            stmt.order_by(User.created_at.desc(), User.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.db.execute(stmt)).all()

        count_stmt = select(func.count()).select_from(User)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
        total = int((await self.db.execute(count_stmt)).scalar_one())

        items = [
            {
                "user": row[0],
                "org_count": int(row[1]),
                "owned_org_count": int(row[2]),
                "document_count": int(row[3]),
            }
            for row in rows
        ]
        return items, total

    async def get_user(self, user_id: int) -> User | None:
        """按 id 查询用户（含软删用户，供后台详情展示）。"""
        stmt = select(User).where(User.id == user_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def _count_active_members_by_org(self, org_ids: list[int]) -> dict[int, int]:
        """按组织批量统计 active 成员数。"""
        if not org_ids:
            return {}
        stmt = (
            select(OrganizationMember.org_id, func.count())
            .where(
                OrganizationMember.org_id.in_(org_ids),
                OrganizationMember.status == "active",
            )
            .group_by(OrganizationMember.org_id)
        )
        rows = (await self.db.execute(stmt)).all()
        return {int(row[0]): int(row[1]) for row in rows}

    async def _count_docs_by_org(self, org_ids: list[int]) -> dict[int, int]:
        """按组织批量统计未删除文档数。"""
        if not org_ids:
            return {}
        stmt = (
            select(Document.org_id, func.count())
            .where(
                Document.org_id.in_(org_ids),
                Document.is_deleted.is_(False),
            )
            .group_by(Document.org_id)
        )
        rows = (await self.db.execute(stmt)).all()
        return {int(row[0]): int(row[1]) for row in rows}

    async def list_owned_orgs(self, user_id: int) -> list[dict]:
        """用户创建的组织（含已解散），附带有效成员数与文档数。"""
        stmt = (
            select(Organization)
            .where(Organization.owner_id == user_id)
            .order_by(Organization.created_at.desc(), Organization.id.desc())
        )
        orgs = list((await self.db.execute(stmt)).scalars().all())
        if not orgs:
            return []
        ids = [o.id for o in orgs]
        member_counts = await self._count_active_members_by_org(ids)
        doc_counts = await self._count_docs_by_org(ids)
        return [
            {
                "org": org,
                "member_count": member_counts.get(org.id, 0),
                "document_count": doc_counts.get(org.id, 0),
            }
            for org in orgs
        ]

    async def list_joined_orgs(self, user_id: int) -> list[dict]:
        """用户加入的组织成员关系（组织未解散，含 active / removed 状态）。"""
        stmt = (
            select(OrganizationMember, Organization)
            .join(Organization, Organization.id == OrganizationMember.org_id)
            .where(
                OrganizationMember.user_id == user_id,
                Organization.is_deleted.is_(False),
            )
            .order_by(OrganizationMember.joined_at.desc())
        )
        rows = (await self.db.execute(stmt)).all()
        return [{"membership": row[0], "org": row[1]} for row in rows]

    async def get_user_stats(self, user_id: int) -> dict[str, int]:
        """统计用户个人空间（org_id IS NULL）的资源数量。"""
        folder_count = await self._count(
            Folder,
            Folder.user_id == user_id,
            Folder.org_id.is_(None),
            Folder.is_deleted.is_(False),
        )
        document_count = await self._count(
            Document,
            Document.user_id == user_id,
            Document.org_id.is_(None),
            Document.is_deleted.is_(False),
        )
        document_indexed_count = await self._count(
            Document,
            Document.user_id == user_id,
            Document.org_id.is_(None),
            Document.is_deleted.is_(False),
            Document.parse_status == "indexed",
        )
        chunk_count = await self._count(
            DocChunk,
            DocChunk.user_id == user_id,
            DocChunk.org_id.is_(None),
            DocChunk.is_deleted.is_(False),
        )
        conversation_count = await self._count(
            Conversation,
            Conversation.user_id == user_id,
            Conversation.is_deleted.is_(False),
        )
        model_config_count = await self._count(
            ModelConfig,
            ModelConfig.user_id == user_id,
            ModelConfig.org_id.is_(None),
            ModelConfig.is_deleted.is_(False),
        )
        return {
            "folder_count": folder_count,
            "document_count": document_count,
            "document_indexed_count": document_indexed_count,
            "chunk_count": chunk_count,
            "conversation_count": conversation_count,
            "model_config_count": model_config_count,
        }

    # ---- 组织列表 / 详情 -------------------------------------------------

    def _org_filters(self, keyword: str, include_deleted: bool) -> list:
        """构造组织列表的过滤条件。"""
        conditions = []
        if not include_deleted:
            conditions.append(Organization.is_deleted.is_(False))
        kw = keyword.strip()
        if kw:
            pattern = f"%{escape_like(kw)}%"
            conditions.append(
                or_(
                    Organization.name.like(pattern, escape="\\"),
                    User.email.like(pattern, escape="\\"),
                    User.nickname.like(pattern, escape="\\"),
                )
            )
        return conditions

    async def list_orgs(
        self,
        page: int,
        page_size: int,
        keyword: str = "",
        include_deleted: bool = False,
    ) -> tuple[list[dict], int]:
        """分页查询组织列表，附带 owner 信息、有效成员数与文档数。"""
        member_sq = (
            select(
                OrganizationMember.org_id.label("org_id"),
                func.count().label("cnt"),
            )
            .where(OrganizationMember.status == "active")
            .group_by(OrganizationMember.org_id)
            .subquery()
        )
        doc_sq = (
            select(
                Document.org_id.label("org_id"),
                func.count().label("cnt"),
            )
            .where(
                Document.is_deleted.is_(False),
                Document.org_id.is_not(None),
            )
            .group_by(Document.org_id)
            .subquery()
        )

        stmt = (
            select(
                Organization,
                User.email,
                User.nickname,
                func.coalesce(member_sq.c.cnt, 0).label("member_count"),
                func.coalesce(doc_sq.c.cnt, 0).label("document_count"),
            )
            .outerjoin(User, User.id == Organization.owner_id)
            .outerjoin(member_sq, member_sq.c.org_id == Organization.id)
            .outerjoin(doc_sq, doc_sq.c.org_id == Organization.id)
        )
        conditions = self._org_filters(keyword, include_deleted)
        if conditions:
            stmt = stmt.where(*conditions)
        stmt = (
            stmt.order_by(Organization.created_at.desc(), Organization.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.db.execute(stmt)).all()

        count_stmt = select(func.count()).select_from(Organization).outerjoin(
            User, User.id == Organization.owner_id
        )
        if conditions:
            count_stmt = count_stmt.where(*conditions)
        total = int((await self.db.execute(count_stmt)).scalar_one())

        items = [
            {
                "org": row[0],
                "owner_email": row[1],
                "owner_nickname": row[2],
                "member_count": int(row[3]),
                "document_count": int(row[4]),
            }
            for row in rows
        ]
        return items, total

    async def get_org_detail(self, org_id: int) -> dict | None:
        """按 id 查询组织（含已解散），附带 owner 信息。"""
        stmt = (
            select(Organization, User.email, User.nickname)
            .outerjoin(User, User.id == Organization.owner_id)
            .where(Organization.id == org_id)
        )
        row = (await self.db.execute(stmt)).first()
        if row is None:
            return None
        return {
            "org": row[0],
            "owner_email": row[1],
            "owner_nickname": row[2],
        }

    async def list_org_members(self, org_id: int) -> list[dict]:
        """列出组织全部成员记录（含已移除），附带用户邮箱与昵称。"""
        stmt = (
            select(OrganizationMember, User.email, User.nickname)
            .outerjoin(User, User.id == OrganizationMember.user_id)
            .where(OrganizationMember.org_id == org_id)
            .order_by(OrganizationMember.joined_at.asc(), OrganizationMember.id.asc())
        )
        rows = (await self.db.execute(stmt)).all()
        return [
            {
                "membership": row[0],
                "email": row[1],
                "nickname": row[2],
            }
            for row in rows
        ]

    async def get_org_stats(self, org_id: int) -> dict[str, int]:
        """统计组织范围内的资源数量。"""
        folder_count = await self._count(
            Folder,
            Folder.org_id == org_id,
            Folder.is_deleted.is_(False),
        )
        document_count = await self._count(
            Document,
            Document.org_id == org_id,
            Document.is_deleted.is_(False),
        )
        document_indexed_count = await self._count(
            Document,
            Document.org_id == org_id,
            Document.is_deleted.is_(False),
            Document.parse_status == "indexed",
        )
        chunk_count = await self._count(
            DocChunk,
            DocChunk.org_id == org_id,
            DocChunk.is_deleted.is_(False),
        )
        model_config_count = await self._count(
            ModelConfig,
            ModelConfig.org_id == org_id,
            ModelConfig.is_deleted.is_(False),
        )
        return {
            "folder_count": folder_count,
            "document_count": document_count,
            "document_indexed_count": document_indexed_count,
            "chunk_count": chunk_count,
            "model_config_count": model_config_count,
        }
