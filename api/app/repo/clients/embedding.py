"""Embedding 客户端：把文本转为向量。

生产路径走 OpenAI 兼容接口（复用用户在 model_configs 配置的 base_url / api_key / 模型名）；
当用户尚未配置（缺 base_url / api_key / 模型名）时，降级为确定性的伪向量，
保证无 key 环境下整条入库管线仍可跑通、Chroma count 仍会增加，方便本地联调验证。
业务内部优先使用自研 Embedder 协议；只有对接 LangChain 组件（ChromaLangChainVectorStore、Retriever）的时候，才包装成 LangChainEmbeddings 适配器
"""
import asyncio
import hashlib
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from langchain_core.embeddings import Embeddings

logger = logging.getLogger(__name__)

# 降级伪向量的维度（与真实 embedding 无关，仅供本地验证流程）
_FALLBACK_DIM = 384

# 自研 Embedder 协议：文本列表 → 向量列表。只定义异步接口：入参字符串列表，返回等长二维浮点向量列表
class Embedder(Protocol):
    """embedding 抽象：文本列表 → 向量列表。"""

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """对一组文本批量转向量，返回与输入等长的向量列表。"""
        ...


class OpenAIEmbedder:
    """OpenAI 兼容 embedding 客户端（异步）。"""

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        # 延迟导入，避免无 openai 时整个模块导入失败
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key)
        self._model = model

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """调用 /embeddings 批量转向量。"""
        resp = await self._client.embeddings.create(model=self._model, input=texts)
        # 按输入顺序对齐（OpenAI 返回 order 与输入一致）
        return [item.embedding for item in resp.data]


class VolcanoArkEmbedder:
    """火山方舟 embedding 客户端：走 /embeddings/multimodal 端点。

    火山方舟的 Doubao-embedding 系列是非标准 multimodal 端点：
    - input 用 {"type": "text", "text": ...} 封装，标准 OpenAI SDK 不适用；
    - 每次请求只返回单个 dense embedding（不支持批量），故逐条请求。
    """

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self._base_url = base_url
        self._api_key = api_key
        self._model = model

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """对文本列表逐条转向量（火山 multimodal 端点不支持批量）。"""
        import httpx

        async with httpx.AsyncClient(
            base_url=self._base_url,
            headers={"Authorization": f"Bearer {self._api_key}"},
            timeout=60.0,
        ) as client:
            embeddings: list[list[float]] = []
            for text in texts:
                resp = await client.post(
                    "/embeddings/multimodal",
                    json={
                        "model": self._model,
                        "input": [{"type": "text", "text": text}],
                        "encoding_format": "float",
                    },
                )
                resp.raise_for_status()
                embeddings.append(resp.json()["data"]["embedding"])
            return embeddings


class DeterministicEmbedder:
    """确定性伪向量：基于文本哈希生成归一化向量，仅用于无 key 开发验证。"""

    def __init__(self, dim: int = _FALLBACK_DIM) -> None:
        self._dim = dim

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """对每段文本生成确定性伪向量。"""
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        """用 sha256 字节 + 字符分布混合得到一个 dim 维、归一化的伪向量。"""
        vec = [0.0] * self._dim
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        for i, byte in enumerate(digest):
            vec[i % self._dim] += (byte - 128) / 128.0
        # 叠加字符分布，提升不同文本间的区分度
        for ch in text:
            vec[ord(ch) % self._dim] += 0.05
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]


def _run_async(coro):
    """在同步上下文中执行协程。

    LangChain 的 ``Embeddings`` 抽象要求同步方法；当调用方本身已在事件循环里时，
    不能直接 ``asyncio.run``，改到独立线程里跑，避免 ``Cannot run the event loop
    while another loop is running``。
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class LangChainEmbeddings(Embeddings):
    """把现有 ``Embedder`` 适配成 LangChain ``Embeddings``。

    不直接用 ``OpenAIEmbeddings`` 的原因：用户级配置解析、火山方舟的
    multimodal 端点、无 key 时的确定性伪向量，都是本项目的业务规则。
    这里只做接口适配，保留原有实现。
    """

    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return _run_async(self._embedder.embed_texts(texts))

    def embed_query(self, text: str) -> list[float]:
        return _run_async(self._embedder.embed_texts([text]))[0]

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embedder.embed_texts(texts)

    async def aembed_query(self, text: str) -> list[float]:
        return (await self._embedder.embed_texts([text]))[0]


def as_langchain_embeddings(embedder: Embedder) -> LangChainEmbeddings:
    """Embedder → LangChain Embeddings 的显式转换入口。"""
    return LangChainEmbeddings(embedder)


def build_embedder(
    base_url: str | None, api_key: str | None, model: str | None
) -> Embedder:
    """构造 embedder：配置齐全走 OpenAI 兼容接口，否则降级为确定性伪向量。

    火山方舟（base_url 含 volces.com）走非标准 multimodal 端点，用专用客户端。
    """
    if base_url and api_key and model:
        if "volces.com" in base_url:
            return VolcanoArkEmbedder(base_url=base_url, api_key=api_key, model=model)
        return OpenAIEmbedder(base_url=base_url, api_key=api_key, model=model)
    logger.warning(
        "未配置默认 embedding（base_url / api_key / embedding_model_name 缺失），"
        "已降级为确定性伪向量，仅用于本地流程验证，请在生产环境补齐配置。"
    )
    return DeterministicEmbedder()