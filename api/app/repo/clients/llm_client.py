"""LLM Chat 客户端：LangChain ``ChatOpenAI`` 封装。

复用用户在 model_configs 配置的 base_url / api_key / model_name，
用 LangChain 的 OpenAI 兼容 ChatModel 指向自定义 base_url。

严格分层：``langchain_openai`` 只允许出现在 repo/ 层；service 层通过
``ChatClient`` / ``as_runnable()`` 使用，不直接 import provider SDK。
"""
from collections.abc import AsyncIterator

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    convert_to_messages,
)


def content_to_text(content) -> str:
    """把 LangChain 的 content（str 或 content blocks）归一化为纯文本。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                # 兼容 {"type": "text", "text": ...} 等 content block 形式
                parts.append(block.get("text") or "")
        return "".join(parts)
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

    def as_runnable(self):
        """返回底层 ChatModel，供 LCEL / LangGraph 直接编排。"""
        return self._llm

    async def complete(
        self, messages: list[dict], temperature: float = 0.7
    ) -> str:
        """发起一次非流式对话，返回助手回复文本。"""
        lc_messages: list[BaseMessage] = convert_to_messages(messages)
        response = await self._llm.bind(temperature=temperature).ainvoke(lc_messages)
        return content_to_text(response.content)

    async def stream_complete(
        self, messages: list[dict], temperature: float = 0.7
    ) -> AsyncIterator[tuple[str, dict | None]]:
        """发起一次流式对话，异步逐段产出 ``(增量文本, usage)``。

        usage 由 ``stream_usage=True`` 保证在末个 chunk 返回；若服务端不支持，
        则为 None，由上层忽略。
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
