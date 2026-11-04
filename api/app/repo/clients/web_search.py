"""联网搜索访问层：调用 Tavily REST 接口（阶段 7 知识库低相关时的兜底）。

严格分层：httpx 只允许出现在 repo/ 层；不引入 tavily-python 依赖，直接按官方
REST 契约 POST /search，再把结果收敛为 types.web.WebResult 供 service 层使用。
"""
import logging

import httpx

from app.config.settings import get_settings
from app.types.web import WebResult

logger = logging.getLogger(__name__)


class WebSearchRepo:
    """Tavily 搜索接口封装（无租户数据，纯外部服务访问）。"""

    def __init__(self) -> None:
        self._settings = get_settings()

    async def search(self, query: str, max_results: int | None = None) -> list[WebResult]:
        """调用 Tavily 检索，返回统一后的结果列表；未配置 Key 时返回空列表。"""
        api_key = self._settings.TAVILY_API_KEY
        if not api_key:
            logger.info("未配置 TAVILY_API_KEY，跳过联网搜索")
            return []

        payload = {
            "api_key": api_key,
            "query": query,
            "max_results": max_results or self._settings.WEB_SEARCH_MAX_RESULTS,
            "search_depth": "basic",
            # 只要结果条目，不要 Tavily 生成的总结答案（避免二次编造）
            "include_answer": False,
            "include_raw_content": False,
        }
        async with httpx.AsyncClient(timeout=self._settings.WEB_SEARCH_TIMEOUT) as client:
            resp = await client.post(self._settings.TAVILY_API_URL, json=payload)
            resp.raise_for_status()
            data = resp.json()

        results: list[WebResult] = []
        for item in data.get("results", []) or []:
            url = (item.get("url") or "").strip()
            title = (item.get("title") or "").strip()
            content = (item.get("content") or "").strip()
            # 无链接或无正文的结果无法溯源，直接丢弃
            if not url or not content:
                continue
            results.append(
                WebResult(
                    title=title or url,
                    url=url,
                    content=content,
                    score=item.get("score"),
                )
            )
        return results
