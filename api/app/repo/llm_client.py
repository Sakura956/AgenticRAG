"""LLM Chat 客户端：OpenAI 兼容对话接口。

复用用户在 model_configs 配置的 base_url / api_key / model_name，
用 openai SDK 的 AsyncOpenAI 指向自定义 base_url，走异步非流式补全。
严格分层：openai SDK 只允许出现在 repo/ 层。
"""


class ChatClient:
    """OpenAI 兼容对话客户端（异步，非流式）。"""

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key)
        self._model = model

    async def complete(
        self, messages: list[dict], temperature: float = 0.7
    ) -> str:
        """发起一次非流式对话，返回助手回复文本。"""
        resp = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            temperature=temperature,
        )
        # 目标接口若未返回内容，回退空串（由上层兜底）
        return resp.choices[0].message.content or ""

    async def stream_complete(
        self, messages: list[dict], temperature: float = 0.7
    ):
        """发起一次流式对话，异步逐段产出增量文本（阶段 5 SSE 用）。

        产出 (text, usage) 二元组：
        - text：本次增量文本片段；
        - usage：若服务端返回了 token 用量则带上，否则为 None。

        用真正的异步流（stream=True），不阻塞事件循环。
        """
        stream = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            temperature=temperature,
            stream=True,
        )
        usage = None
        async for chunk in stream:
            # 部分 OpenAI 兼容服务会在末尾返回 usage（未开启 stream_options 时可能为空）
            chunk_usage = getattr(chunk, "usage", None)
            if chunk_usage is not None:
                usage = {
                    "prompt_tokens": getattr(chunk_usage, "prompt_tokens", None),
                    "completion_tokens": getattr(chunk_usage, "completion_tokens", None),
                    "total_tokens": getattr(chunk_usage, "total_tokens", None),
                }
            if not chunk.choices:
                continue
            text = getattr(chunk.choices[0].delta, "content", None) or ""
            if text:
                yield text, usage