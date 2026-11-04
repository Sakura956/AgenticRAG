"""联网搜索服务单元测试：外部失败必须降级为空结果，不影响对话主链路。"""
import asyncio

from app.repo.clients import web_search
from app.service.web_search_service import WebSearchService
from app.types.web import WebResult


def test_search_degrades_to_empty_on_failure(monkeypatch) -> None:
    async def boom(self, query, max_results=None):
        raise RuntimeError("network down")

    monkeypatch.setattr(web_search.WebSearchRepo, "search", boom)
    assert asyncio.run(WebSearchService().search("任意问题")) == []


def test_search_returns_repo_results(monkeypatch) -> None:
    expected = [WebResult(title="t", url="https://x", content="c", score=0.9)]

    async def ok(self, query, max_results=None):
        return expected

    monkeypatch.setattr(web_search.WebSearchRepo, "search", ok)
    assert asyncio.run(WebSearchService().search("任意问题")) == expected
