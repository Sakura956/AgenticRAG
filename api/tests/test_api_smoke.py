"""应用装配冒烟测试：健康检查与路由注册（不依赖数据库 / Redis）。"""
from fastapi.testclient import TestClient

from main import app


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_openapi_contains_core_routes() -> None:
    with TestClient(app) as client:
        schema = client.get("/openapi.json").json()

    paths = schema["paths"]
    for path in (
        "/auth/login",
        "/documents",
        "/documents/{document_id}",
        "/conversations/{conversation_id}/messages",
        "/chat",
        "/chat/stream",
        "/model-configs",
        "/admin/overview",
        "/admin/users",
        "/admin/organizations",
    ):
        assert path in paths
