"""联网搜索业务：知识库低相关时的兜底检索（阶段 7）。

联网搜索是外部公共服务，不涉及租户数据，故方法不带 user_id；异常在此收敛为
空结果，让对话链路回退到固定拒答话术，绝不因外部服务抖动而报错。
"""
import logging

from app.repo.clients.web_search import WebSearchRepo
from app.types.web import WebResult

logger = logging.getLogger(__name__)


class WebSearchService:
    """联网检索兜底编排。"""

    async def search(self, query: str) -> list[WebResult]:
        """检索网络；未配置 Key / 接口失败 / 超时统一返回空列表。"""
        try:
            return await WebSearchRepo().search(query)
        except Exception:  # noqa: BLE001 - 外部服务失败不影响主链路，降级为空结果
            logger.exception("联网搜索失败，按无结果处理")
            return []
