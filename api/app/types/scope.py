"""知识范围与工作区上下文：跨层共享的值对象（无业务逻辑）。"""
from dataclasses import dataclass
from typing import Literal

# 知识范围类型：个人 / 组织
ScopeKind = Literal["personal", "org"]

# 问答检索范围：个人 / 组织 / 个人 + 组织
KbScope = Literal["personal", "org", "both"]


@dataclass(frozen=True)
class KnowledgeScope:
    """资源归属范围：个人按 user_id，组织按 org_id。"""

    kind: ScopeKind
    owner_id: int

    @classmethod
    def personal(cls, user_id: int) -> "KnowledgeScope":
        """构造个人范围。"""
        return cls(kind="personal", owner_id=user_id)

    @classmethod
    def organization(cls, org_id: int) -> "KnowledgeScope":
        """构造组织范围。"""
        return cls(kind="org", owner_id=org_id)

    @property
    def org_id(self) -> int | None:
        """数据库 / 向量库使用的 org_id：个人为 None。"""
        return self.owner_id if self.kind == "org" else None


@dataclass(frozen=True)
class WorkspaceContext:
    """一次请求的工作区上下文：当前用户 + 目标范围 + 组织角色。"""

    user_id: int
    scope: KnowledgeScope
    # 个人空间为 None；组织空间为 owner / member
    role: str | None = None

    @property
    def org_id(self) -> int | None:
        """当前组织 id（个人空间为空）。"""
        return self.scope.org_id

    @property
    def is_org_owner(self) -> bool:
        """是否处于组织空间且为 owner。"""
        return self.scope.kind == "org" and self.role == "owner"
