"""系统管理后台业务逻辑：只读统计与列表查询，不涉及任何写操作。"""
from datetime import datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.repo.repositories.admin_repo import AdminRepo
from app.types.admin import (
    AdminJoinedOrgItem,
    AdminOrgDetail,
    AdminOrgItem,
    AdminOrgMember,
    AdminOrgStats,
    AdminOverviewResponse,
    AdminOwnedOrgItem,
    AdminUserDetail,
    AdminUserItem,
    AdminUserStats,
    PageResponse,
)
from app.types.auth import UserRole


class AdminService:
    """管理后台的业务编排（全部为只读查询）。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = AdminRepo(db)

    async def get_overview(self) -> AdminOverviewResponse:
        """系统概览统计：用户 / 组织 / 文档 / 会话等总量与近期新增。"""
        now = datetime.utcnow()
        since_7d = now - timedelta(days=7)
        since_30d = now - timedelta(days=30)
        return AdminOverviewResponse(
            user_total=await self.repo.count_users(),
            user_new_7d=await self.repo.count_users_created_since(since_7d),
            user_new_30d=await self.repo.count_users_created_since(since_30d),
            admin_total=await self.repo.count_admins(),
            org_total=await self.repo.count_orgs(),
            org_deleted_total=await self.repo.count_deleted_orgs(),
            document_total=await self.repo.count_documents(),
            document_indexed_total=await self.repo.count_indexed_documents(),
            chunk_total=await self.repo.count_chunks(),
            conversation_total=await self.repo.count_conversations(),
            message_total=await self.repo.count_messages(),
            model_config_total=await self.repo.count_model_configs(),
        )

    async def list_users(
        self,
        page: int,
        page_size: int,
        keyword: str = "",
        role: UserRole | None = None,
        include_deleted: bool = False,
    ) -> PageResponse[AdminUserItem]:
        """分页查询用户列表。"""
        rows, total = await self.repo.list_users(
            page=page,
            page_size=page_size,
            keyword=keyword,
            role=role,
            include_deleted=include_deleted,
        )
        items = [
            AdminUserItem(
                id=row["user"].id,
                email=row["user"].email,
                nickname=row["user"].nickname,
                role=UserRole(row["user"].role),
                is_deleted=row["user"].is_deleted,
                org_count=row["org_count"],
                owned_org_count=row["owned_org_count"],
                document_count=row["document_count"],
                last_login_at=row["user"].last_login_at,
                created_at=row["user"].created_at,
            )
            for row in rows
        ]
        return PageResponse[AdminUserItem](
            items=items, total=total, page=page, page_size=page_size
        )

    async def get_user_detail(self, user_id: int) -> AdminUserDetail:
        """用户详情：基本信息 + 组织归属 + 个人资源统计。"""
        user = await self.repo.get_user(user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在"
            )
        owned_rows = await self.repo.list_owned_orgs(user_id)
        joined_rows = await self.repo.list_joined_orgs(user_id)
        stats = await self.repo.get_user_stats(user_id)
        return AdminUserDetail(
            id=user.id,
            email=user.email,
            nickname=user.nickname,
            role=UserRole(user.role),
            is_deleted=user.is_deleted,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
            owned_orgs=[
                AdminOwnedOrgItem(
                    id=row["org"].id,
                    name=row["org"].name,
                    is_deleted=row["org"].is_deleted,
                    member_count=row["member_count"],
                    document_count=row["document_count"],
                    created_at=row["org"].created_at,
                )
                for row in owned_rows
            ],
            joined_orgs=[
                AdminJoinedOrgItem(
                    org_id=row["org"].id,
                    org_name=row["org"].name,
                    role=row["membership"].role,
                    status=row["membership"].status,
                    joined_at=row["membership"].joined_at,
                )
                for row in joined_rows
            ],
            stats=AdminUserStats(**stats),
        )

    async def list_organizations(
        self,
        page: int,
        page_size: int,
        keyword: str = "",
        include_deleted: bool = False,
    ) -> PageResponse[AdminOrgItem]:
        """分页查询组织列表。"""
        rows, total = await self.repo.list_orgs(
            page=page,
            page_size=page_size,
            keyword=keyword,
            include_deleted=include_deleted,
        )
        items = [
            AdminOrgItem(
                id=row["org"].id,
                name=row["org"].name,
                is_deleted=row["org"].is_deleted,
                owner_id=row["org"].owner_id,
                owner_email=row["owner_email"],
                owner_nickname=row["owner_nickname"],
                member_count=row["member_count"],
                document_count=row["document_count"],
                created_at=row["org"].created_at,
            )
            for row in rows
        ]
        return PageResponse[AdminOrgItem](
            items=items, total=total, page=page, page_size=page_size
        )

    async def get_organization_detail(self, org_id: int) -> AdminOrgDetail:
        """组织详情：基本信息 + 成员列表 + 资源统计。"""
        row = await self.repo.get_org_detail(org_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="组织不存在"
            )
        org = row["org"]
        member_rows = await self.repo.list_org_members(org_id)
        stats = await self.repo.get_org_stats(org_id)
        return AdminOrgDetail(
            id=org.id,
            name=org.name,
            is_deleted=org.is_deleted,
            owner_id=org.owner_id,
            owner_email=row["owner_email"],
            owner_nickname=row["owner_nickname"],
            created_at=org.created_at,
            members=[
                AdminOrgMember(
                    user_id=item["membership"].user_id,
                    email=item["email"],
                    nickname=item["nickname"],
                    role=item["membership"].role,
                    status=item["membership"].status,
                    joined_at=item["membership"].joined_at,
                )
                for item in member_rows
            ],
            stats=AdminOrgStats(**stats),
        )
