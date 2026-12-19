"""聊天 / 消息相关的请求、响应与角色枚举。"""
import enum
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class MessageRole(str, enum.Enum):
    """消息角色（与 chat_messages.role 对齐）。"""

    HUMAN = "human"
    AI = "ai"
    SYSTEM = "system"


class ChatRequest(BaseModel):
    """发起一次对话的请求体。

    conversation_id 为空时，服务端自动创建新会话；否则挂到已有会话继续多轮。
    use_kb=True 时走 RAG（检索知识库）；folder_id 为空表示检索全知识库。
    use_web=True 时，知识库低相关 / 空结果会再尝试联网搜索兜底（需配置 TAVILY_API_KEY）。
    """

    conversation_id: int | None = Field(default=None, description="会话 id，空表示新建会话")
    message: str = Field(..., min_length=1, max_length=20000, description="本轮用户消息")
    use_kb: bool = Field(default=False, description="是否使用知识库检索")
    use_web: bool = Field(
        default=False, description="知识库低相关时是否允许联网搜索兜底"
    )
    folder_id: int | None = Field(default=None, description="限定检索的文件夹 id，空表示全知识库")
    kb_scope: Literal["personal", "org", "both"] = Field(
        default="personal", description="知识库检索范围：个人 / 组织 / 个人+组织"
    )
    org_id: int | None = Field(
        default=None, description="组织 id；kb_scope 为 org 或 both 时必填"
    )


class Source(BaseModel):
    """单条引用溯源：编号与答案中的 [n] 对应。

    source_type="kb" 为知识库命中（含 document_id / chunk_index）；
    source_type="web" 为联网兜底结果（含 url，document_id / chunk_index 为空）。
    """

    index: int = Field(..., description="引用编号（从 1 开始）")
    source_type: Literal["kb", "web"] = Field(default="kb", description="来源类型：知识库 / 联网")
    document_id: int | None = Field(default=None, description="来源文档 id（联网来源为空）")
    filename: str = Field(..., description="来源名称（知识库为文件名，联网为网页标题）")
    chunk_index: int | None = Field(default=None, description="chunk 在文档内的序号（联网来源为空）")
    excerpt: str = Field(..., description="chunk / 网页摘要（截断）")
    score: float | None = Field(default=None, description="相关度分（可选）")
    url: str | None = Field(default=None, description="网页链接（仅联网来源）")
    scope: Literal["personal", "org"] = Field(
        default="personal", description="来源范围：个人知识库 / 组织知识库"
    )
    org_id: int | None = Field(default=None, description="来源所属组织 id（个人来源为空）")


class QuotaSnapshot(BaseModel):
    """对话返回的默认模型剩余额度摘要（仅实际使用系统默认模型时返回）。"""

    daily_remaining: int | None = None
    monthly_remaining: int | None = None
    total_remaining: int | None = None
    blocked: bool = False


class ChatResponse(BaseModel):
    """对话返回体：服务端落库的会话 id + 助手回复 + 引用溯源（RAG 路径才返回）。"""

    conversation_id: int
    reply: str
    sources: list[Source] | None = Field(default=None, description="引用溯源列表（非知识库路径为 None）")
    model_source: str | None = Field(
        default=None, description="本轮使用的模型来源：personal / org / system_default"
    )
    quota: QuotaSnapshot | None = Field(
        default=None, description="系统默认模型剩余额度摘要（无则 None）"
    )


class ChatMessageResponse(BaseModel):
    """消息响应体。"""

    id: int
    conversation_id: int
    role: MessageRole
    content: str
    sources: dict | None
    created_at: datetime