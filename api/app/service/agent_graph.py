"""Agentic RAG 状态机（LangGraph）。

把原来写死在 ``ChatService.chat_stream`` 里的分支（检索 → 低相关判断 →
联网兜底 → 生成）显式建模成一张图：

    START → rewrite → retrieve ─┬─(命中)──────────────→ generate → END
                                ├─(低相关 & 允许联网)→ web_search ─┬→ generate
                                └─(低相关 & 禁止联网)→ reject ────┴→ END

图是「确定性路由」而不是自由 tool-calling：检索阈值、拒答话术、引用编号
都是产品契约，不能交给模型临场决定。租户信息（user_id / folder_id）
通过闭包注入节点，不进入任何提示词或 tool schema。
"""
from typing import TypedDict

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from app.repo.clients.llm_client import ChatClient, content_to_text, usage_to_dict
from app.service.context_builder import (
    build_kb_sources_and_context,
    build_web_sources_and_context,
)
from app.service.prompts import (
    REJECT_ANSWER,
    REWRITE_SYSTEM,
    SYSTEM_PROMPT_RAG,
    SYSTEM_PROMPT_WEB,
    is_followup,
)
from app.service.quota_service import UsageCollector, messages_text
from app.service.retrieval_service import RetrievalService
from app.service.web_search_service import WebSearchService
from app.types.scope import KnowledgeScope


class RagState(TypedDict, total=False):
    """图的状态：所有字段都是可选的，由节点按需更新。"""

    question: str                 # 用户原始输入
    query: str                    # 改写后的独立问题
    history: list[BaseMessage]    # LangChain 消息历史
    folder_id: int | None
    use_web: bool
    # 检索结果
    rejected: bool
    reject_reason: str | None
    hits: list
    sources: list
    context: str
    source_mode: str              # "kb" | "web"
    answer: str
    usage: dict | None
    rewrite_usage: dict | None


def build_rag_graph(
    *,
    retrieval: RetrievalService,
    chat_client: ChatClient,
    user_id: int,
    folder_id: int | None,
    use_web: bool,
    history: list[BaseMessage],
    rewrite_chain,
    scopes: list[KnowledgeScope] | None = None,
    usage_collector: UsageCollector | None = None,
):
    """按请求上下文编译一张状态图。

    每次请求重新 ``compile()`` 的成本可以忽略；好处是 user_id / folder_id /
    history 全部通过闭包注入，不存在跨请求串租户的风险。
    usage_collector 非空时（仅系统默认模型且非管理员）节点会把本轮改写 / 生成
    调用的 usage（或兜底估算）上报给它用于计量。
    """
    llm = chat_client.as_runnable()

    async def rewrite_node(state: RagState) -> dict:
        """只在「指代不明的追问」时调用 LLM 改写，避免无谓调用。"""
        question = state["question"]
        query = question
        rewrite_usage = None
        if state.get("history") and is_followup(question):
            rewritten = await rewrite_chain.ainvoke(
                {"history": state["history"], "question": question}
            )
            if isinstance(rewritten, str):
                text = rewritten
            else:
                text = content_to_text(getattr(rewritten, "content", rewritten))
                rewrite_usage = usage_to_dict(rewritten)
            query = (text or question).strip() or question
            if usage_collector is not None:
                prompt_text = "\n".join(
                    [REWRITE_SYSTEM, messages_text(list(state.get("history") or []))]
                    + [question]
                )
                usage_collector.add(rewrite_usage, prompt_text, text or "")
        return {"query": query, "rewrite_usage": rewrite_usage}

    async def retrieve_node(state: RagState) -> dict:
        """知识库双路召回；低相关 / 空结果时标记 rejected，交给条件边分流。"""
        query = state.get("query") or state["question"]
        if scopes:
            outcome = await retrieval.search(user_id, query, folder_id, scopes=scopes)
        else:
            # 兼容旧调用 / 测试替身：未显式指定范围时沿用默认个人范围签名
            outcome = await retrieval.search(user_id, query, folder_id)
        if outcome.rejected:
            return {
                "rejected": True,
                "reject_reason": outcome.reject_reason,
                "hits": [],
                "sources": [],
                "context": "",
            }
        sources, context = build_kb_sources_and_context(outcome.hits)
        return {
            "rejected": False,
            "reject_reason": None,
            "hits": outcome.hits,
            "sources": sources,
            "context": context,
            "source_mode": "kb",
        }

    async def web_search_node(state: RagState) -> dict:
        """联网兜底：仅在知识库低相关且用户开启开关时进入。"""
        query = state.get("query") or state["question"]
        results = await WebSearchService().search(query)
        if not results:
            return {"rejected": True, "sources": [], "context": "", "source_mode": "web"}
        sources, context = build_web_sources_and_context(results)
        return {
            "rejected": False,
            "sources": sources,
            "context": context,
            "source_mode": "web",
        }

    async def generate_node(state: RagState) -> dict:
        """LCEL 风格的消息组装 + ChatModel 调用；流式 token 由 LangGraph messages 模式捕获。"""
        mode = state.get("source_mode", "kb")
        if mode == "web":
            system_prompt = SYSTEM_PROMPT_WEB
            heading = "网络搜索结果"
        else:
            system_prompt = SYSTEM_PROMPT_RAG
            heading = "参考资料"

        messages: list[BaseMessage] = [
            SystemMessage(content=f"{system_prompt}\n\n{heading}：\n{state.get('context', '')}")
        ]
        messages += state.get("history") or []
        messages.append(
            HumanMessage(content=state.get("query") or state["question"])
        )

        # 用 astream 而非 ainvoke：只有真正流式调用，LangGraph 的 messages
        # 模式才能捕获到 token 并转发给 SSE。节点自身仍返回完整答案。
        parts: list[str] = []
        usage = None
        prompt_text = messages_text(messages)
        try:
            async for chunk in llm.bind(temperature=0.5).astream(messages):
                text = content_to_text(chunk.content)
                if text:
                    parts.append(text)
                chunk_usage = usage_to_dict(chunk)
                if chunk_usage is not None:
                    usage = chunk_usage
        finally:
            # 正常结束、异常或客户端断开都上报一次：有真实 usage 用真实值，否则按已生成文本估算
            if usage_collector is not None:
                usage_collector.add(usage, prompt_text, "".join(parts))

        return {"answer": "".join(parts), "usage": usage}

    async def reject_node(state: RagState) -> dict:
        """固定拒答，不调用 LLM，避免编造。"""
        return {"answer": REJECT_ANSWER, "sources": [], "usage": None}

    def route_after_retrieve(state: RagState) -> str:
        if not state.get("rejected"):
            return "generate"
        return "web_search" if state.get("use_web") else "reject"

    def route_after_web(state: RagState) -> str:
        return "generate" if not state.get("rejected") else "reject"

    graph = StateGraph(RagState)
    graph.add_node("rewrite", rewrite_node)
    graph.add_node("retrieve", retrieve_node)
    graph.add_node("web_search", web_search_node)
    graph.add_node("generate", generate_node)
    graph.add_node("reject", reject_node)

    graph.add_edge(START, "rewrite")
    graph.add_edge("rewrite", "retrieve")
    graph.add_conditional_edges(
        "retrieve",
        route_after_retrieve,
        {"generate": "generate", "web_search": "web_search", "reject": "reject"},
    )
    graph.add_conditional_edges(
        "web_search", route_after_web, {"generate": "generate", "reject": "reject"}
    )
    graph.add_edge("generate", END)
    graph.add_edge("reject", END)

    return graph.compile()


async def run_rag_graph(
    *,
    retrieval: RetrievalService,
    chat_client: ChatClient,
    user_id: int,
    question: str,
    folder_id: int | None,
    use_web: bool,
    history: list[BaseMessage],
    rewrite_chain,
    scopes: list[KnowledgeScope] | None = None,
    usage_collector: UsageCollector | None = None,
) -> RagState:
    """非流式执行：返回最终状态（answer / sources / usage）。"""
    graph = build_rag_graph(
        retrieval=retrieval,
        chat_client=chat_client,
        user_id=user_id,
        folder_id=folder_id,
        use_web=use_web,
        history=history,
        rewrite_chain=rewrite_chain,
        scopes=scopes,
        usage_collector=usage_collector,
    )
    return await graph.ainvoke(
        {
            "question": question,
            "query": question,
            "history": history,
            "folder_id": folder_id,
            "use_web": use_web,
        }
    )
