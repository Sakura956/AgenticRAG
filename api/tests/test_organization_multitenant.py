"""组织多租户升级的核心逻辑单元测试（纯逻辑，不依赖数据库 / Chroma）。"""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.repo.vector.vector_store import VectorStore
from app.service.index_service import IndexService
from app.service.notification_service import _to_response as notification_to_response
from app.service.organization_service import OrganizationService
from app.service.rebuild_service import RebuildService
from app.service.retrieval_service import RetrievalService, RetrievedChunk
from app.types import auth as auth_types
from app.types.notification import NotificationResponse, NotificationType
from app.types.organization import InviteStatus, OrganizationRole
from app.types.scope import KnowledgeScope


def test_personal_and_org_scope_where() -> None:
    """个人范围按 user_id + org_id=0；组织范围只看 org_id。"""
    personal = VectorStore._scope_where(7, None)
    assert personal == {
        "$and": [{"user_id": {"$eq": 7}}, {"org_id": {"$eq": 0}}]
    }
    org = VectorStore._scope_where(7, 12)
    assert org == {"org_id": {"$eq": 12}}


def test_knowledge_scope_org_id_property() -> None:
    """个人范围 org_id 为空，组织范围返回组织 id。"""
    assert KnowledgeScope.personal(3).org_id is None
    assert KnowledgeScope.organization(9).org_id == 9


def test_merge_scopes_rrf_deduplicates_and_sorts() -> None:
    """跨范围 RRF 合并：同 key 分值累加并排到最前，结果去重。"""
    personal = [
        RetrievedChunk("k1", "a", 1, "a.pdf", 0, rrf_score=1 / 60, scope="personal"),
        RetrievedChunk("k2", "b", 1, "a.pdf", 1, rrf_score=1 / 61, scope="personal"),
    ]
    org = [
        RetrievedChunk("k2", "b", 1, "a.pdf", 1, rrf_score=1 / 60, scope="org", org_id=9),
        RetrievedChunk("k3", "c", 2, "b.pdf", 0, rrf_score=1 / 61, scope="org", org_id=9),
    ]
    merged = RetrievalService._merge_scopes([personal, org])
    assert [c.key for c in merged] == ["k2", "k1", "k3"]
    assert merged[0].rrf_score == pytest.approx(1 / 61 + 1 / 60)
    assert merged[0].scope == "personal"


def test_chroma_metadata_writes_org_id_zero_for_personal() -> None:
    """个人文档写入 org_id=0；组织文档写入真实 org_id。"""
    chunk = SimpleNamespace(
        metadata={
            "user_id": 5,
            "org_id": None,
            "folder_id": None,
            "document_id": 10,
            "filename": "a.pdf",
            "chunk_index": 0,
        }
    )
    meta = IndexService._chroma_metadata(chunk)
    assert meta["org_id"] == 0
    assert meta["folder_id"] == 0

    chunk.metadata["org_id"] = 9
    assert IndexService._chroma_metadata(chunk)["org_id"] == 9

    rebuilt_meta = RebuildService._chroma_metadata(
        {
            "user_id": 5,
            "folder_id": None,
            "document_id": 10,
            "filename": "a.pdf",
            "chunk_index": 0,
        },
        org_id=9,
    )
    assert rebuilt_meta["org_id"] == 9


def test_register_request_org_validation() -> None:
    """组织账号必须填写组织名称，个人账号会清空 org_name。"""
    personal = auth_types.RegisterRequest(
        email="a@example.com",
        password="secret123",
        account_type="personal",
        org_name="ignored",
    )
    assert personal.org_name is None

    with pytest.raises(ValidationError):
        auth_types.RegisterRequest(
            email="a@example.com",
            password="secret123",
            account_type="organization",
            org_name="   ",
        )

    org = auth_types.RegisterRequest(
        email="a@example.com",
        password="secret123",
        account_type="organization",
        org_name=" 团队 ",
    )
    assert org.org_name == "团队"


def test_invite_expired_transitions_and_raises_410() -> None:
    """过期邀请会被落库标记为 expired 并返回 410。"""

    class FakeInviteRepo:
        def __init__(self) -> None:
            self.calls: list[tuple] = []

        async def transition_status(self, *args):
            self.calls.append(args)
            return 1

    class FakeDB:
        def __init__(self) -> None:
            self.committed = False

        async def commit(self) -> None:
            self.committed = True

    service = OrganizationService.__new__(OrganizationService)
    service.invite_repo = FakeInviteRepo()
    service.db = FakeDB()
    invite = SimpleNamespace(
        id=8,
        status="pending",
        expires_at=datetime.utcnow() - timedelta(minutes=1),
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(service._ensure_pending(invite))
    assert exc.value.status_code == 410
    assert service.invite_repo.calls[0][0] == 8
    assert service.invite_repo.calls[0][1] == "pending"
    assert service.invite_repo.calls[0][2] == InviteStatus.EXPIRED.value
    assert service.db.committed is True


def test_invite_non_pending_raises_410_without_update() -> None:
    """非 pending 邀请直接返回 410，不触发状态更新。"""

    class FakeInviteRepo:
        async def transition_status(self, *args):
            raise AssertionError("不应触发状态更新")

    class FakeDB:
        async def commit(self) -> None:
            pass

    service = OrganizationService.__new__(OrganizationService)
    service.invite_repo = FakeInviteRepo()
    service.db = FakeDB()
    invite = SimpleNamespace(
        id=9,
        status="revoked",
        expires_at=datetime.utcnow() + timedelta(days=1),
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(service._ensure_pending(invite))
    assert exc.value.status_code == 410


def test_notification_response_maps_invite_status() -> None:
    """通知响应保留 org_invite 关联状态，供前端禁用失效按钮。"""
    row = SimpleNamespace(
        id=1,
        type="org_invite",
        title="组织邀请",
        content="alice 邀请你加入组织「团队」",
        payload={"invite_id": 3, "org_id": 2},
        is_read=False,
        read_at=None,
        created_at=datetime.utcnow(),
    )
    resp = notification_to_response(row, "pending")
    assert isinstance(resp, NotificationResponse)
    assert resp.type == NotificationType.ORG_INVITE
    assert resp.invite_status == "pending"
    assert OrganizationRole.MEMBER.value == "member"
