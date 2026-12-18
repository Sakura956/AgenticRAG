"""LLM Chat 客户端：LangChain ``ChatOpenAI`` 封装。

复用用户在 model_configs 配置的 base_url / api_key / model_name，
用 LangChain 的 OpenAI 兼容 ChatModel 指向自定义 base_url。

严格分层：``langchain_openai`` 只允许出现在 repo/ 层；service 层通过
``ChatClient`` / ``as_runnable()`` 使用，不直接 import provider SDK。

职责：封装所有 OpenAI 兼容大模型的调用，屏蔽底层 LangChain 实现细节，
向上层 service 提供统一的非流式 / 流式调用接口；同时做数据格式适配，对齐后端内部模型、前端返回契约。
"""
#异步迭代器类型注解，流式接口返回异步生成器
from collections.abc import AsyncIterator

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    convert_to_messages,
)


def content_to_text(content) -> str:
    """把 LangChain 的 content（str 或 content blocks）归一化为纯文本。"""
    """penAI 兼容接口的content有两种格式，普通字符串和多模态block数组形式，
    LangChain 直接透传原始 content，上层业务（service 聊天逻辑、SSE 流式推送）只需要纯文本"""
    # 普通字符串直接返回
    if isinstance(content, str):
        return content
    #如果是列表（content‑blocks）：遍历每个块，取字符串或者字典里`text`字段，拼接成纯文本
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                # 兼容 {"type": "text", "text": ...} 等 content block 形式
                parts.append(block.get("text") or "")
        return "".join(parts)
    #兜底：任何其他类型，转字符串；空值返回空字符串
    return str(content or "")


def usage_to_dict(message: AIMessage | AIMessageChunk) -> dict | None:
    """把 LangChain 的 usage_metadata 转成前端契约的 token 用量字段。"""
    usage = getattr(message, "usage_metadata", None)
    if not usage:
        return None
    return {
        "prompt_tokens": usage.get("input_tokens"),
        "completion_tokens": usage.get("output_tokens"),
        "total_tokens": usage.get("total_tokens"),
    }


class ChatClient:
    """OpenAI 兼容对话客户端（LangChain ChatModel 适配）。"""

    #收来自上层service/model_config_service.py解析出来的用户模型配置，初始化 ChatOpenAI
    def __init__(
        self, base_url: str, api_key: str, model: str, stream_usage: bool = True
    ) -> None:
        from langchain_openai import ChatOpenAI

        self._llm = ChatOpenAI(
            base_url=base_url,
            api_key=api_key,
            model=model,
            # 流式时让服务端返回 usage（OpenAI 兼容接口需 stream_options）。
            # 不支持该参数的服务可在 Settings 里关闭 LLM_STREAM_USAGE。
            stream_usage=stream_usage,
        )
        self._model = model

    #项目 RAG 核心逻辑用了LCEL 表达式、LangGraph 状态机，这两套组件需要传入 LangChain 的Runnable对象
    def as_runnable(self):
        """返回底层 ChatModel，供 LCEL / LangGraph 直接编排。"""
        return self._llm

    #非流式调用
    async def complete(
        self, messages: list[dict], temperature: float = 0.7
    ) -> str:
        """发起一次非流式对话，返回助手回复文本。"""
        lc_messages: list[BaseMessage] = convert_to_messages(messages)#转换为 LangChain 的 BaseMessage 类型
        response = await self._llm.bind(temperature=temperature).ainvoke(lc_messages)
        return content_to_text(response.content)

    #流式调用
    async def stream_complete(
        self, messages: list[dict], temperature: float = 0.7
    ) -> AsyncIterator[tuple[str, dict | None]]:
        """发起一次流式对话，异步逐段产出 ``(增量文本, usage)``。

        usage 由 ``stream_usage=True`` 保证在末个 chunk 返回；若服务端不支持，
        则为 None，由上层忽略。

        AsyncIterator[tuple[str, dict | None]]，每一次迭代返回：当前增量文本片段, token用量字典或者None
        """
        lc_messages: list[BaseMessage] = convert_to_messages(messages)
        usage = None
        async for chunk in self._llm.bind(temperature=temperature).astream(lc_messages):
            chunk_usage = usage_to_dict(chunk)
            if chunk_usage is not None:
                usage = chunk_usage
            text = content_to_text(chunk.content)
            if text:
                yield text, usage
