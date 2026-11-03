"""联网搜索结果类型（阶段 7 兜底）。"""
from pydantic import BaseModel, Field


class WebResult(BaseModel):
    """一条联网搜索结果，供拼入 Prompt 与引用面板展示。"""

    title: str = Field(..., description="结果标题")
    url: str = Field(..., description="结果链接")
    content: str = Field(..., description="结果正文摘要")
    score: float | None = Field(default=None, description="Tavily 相关度分（可选）")
