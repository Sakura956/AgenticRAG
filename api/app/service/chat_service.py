"""聊天业务逻辑：会话 CRUD + 对话（LangChain / LangGraph，阶段 8）。

实现分工：
- 普通对话：LCEL（Prompt → ChatModel → 流式输出）
- 追问改写：LCEL（Prompt → ChatModel → StrOutputParser）
- 知识库对话：LangGraph 状态机（rewrite → retrieve → web_search / reject → generate）
- 对外契约（SSE 事件、sources 快照、事务边界）仍由本服务保证，LangChain 不接管。
"""
import asyncio
import logging
from collections.abc import AsyncIterator

from fastapi import HTTPException, status
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    trim_messages,
)
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.repo.repositories.chat_message_repo import ChatMessageRepo
from app.repo.repositories.conversation_repo import ConversationRepo
from app.repo.crypto import decrypt_secret
from app.repo.clients.llm_client import ChatClient, content_to_text, usage_to_dict
from app.repo.repositories.model_config_repo import ModelConfigRepo
from app.repo.db.models import ChatMessage, Conversation
from app.service.agent_graph import build_rag_graph, run_rag_graph
from app.service.context_builder import (
    build_kb_sources_and_context,
    build_web_sources_and_context,
    source_snapshot,
)
from app.service.organization_service import OrganizationService
from app.service.prompts import REWRITE_SYSTEM, SYSTEM_PROMPT, is_followup
from app.service.retrieval_service import RetrievalService
from app.types.scope import KnowledgeScope
from app.types.chat import (
    ChatMessageResponse,
    ChatRequest,
    ChatResponse,
    MessageRole,
    Source,
)
from app.types.conversation import ConversationCreate, ConversationResponse
from app.types.web import WebResult

logger = logging.getLogger(__name__)

# 多轮记忆注入的历史条数（human+ai 合计约 5 轮）
MEMORY_LIMIT = 10

# 兼容旧 import
_is_followup = is_followup

# 流式空闲多久发心跳（秒）
_HEARTBEAT_INTERVAL = 15.0


def _conversation_to_response(conv: Conversation) -> ConversationResponse:
    """把 ORM 会话转成响应模型。"""
    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


def _message_to_response(message: ChatMessage) -> ChatMessageResponse:
    """把 ORM 消息转成响应模型。"""
    return ChatMessageResponse(
        id=message.id,
        conversation_id=message.conversation_id,
        role=MessageRole(message.role),
        content=message.content,
        sources=message.sources,
        created_at=message.created_at,
    )


def _to_lc_message(message: ChatMessage) -> BaseMessage | None:
    """把 chat_messages 行转成 LangChain 消息；system 历史不注入。"""
    if message.role == MessageRole.HUMAN.value:
        return HumanMessage(content=message.content)
    if message.role == MessageRole.AI.value:
        return AIMessage(content=message.content)
    return None


class ChatService:
    """会话与聊天的业务编排。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.conv_repo = ConversationRepo(db)
        self.msg_repo = ChatMessageRepo(db)

    # ---- 会话 CRUD -------------------------------------------------------

    async def list_conversations(self, user_id: int) -> list[ConversationResponse]:
        """列出某用户的全部会话。"""
        conversations = await self.conv_repo.list_by_user(user_id)
        return [_conversation_to_response(c) for c in conversations]

    async def create_conversation(
        self, user_id: int, req: ConversationCreate
    ) -> ConversationResponse:
        """创建会话（title 可空，默认「新对话」）。"""
        title = (req.title or "").strip() or "新对话"
        conversation = await self.conv_repo.create(user_id, title)
        await self.db.commit()
        await self.db.refresh(conversation)
        return _conversation_to_response(conversation)

    async def get_messages(
        self, user_id: int, conversation_id: int
    ) -> list[ChatMessageResponse]:
        """查询某会话的全部消息（校验归属）。"""
        await self._require_owned_conversation(user_id, conversation_id)
        messages = await self.msg_repo.list_by_conversation(user_id, conversation_id)
        return [_message_to_response(m) for m in messages]

    async def delete_conversation(self, user_id: int, conversation_id: int) -> None:
        """软删除会话。"""
        conversation = await self._require_owned_conversation(user_id, conversation_id)
        await self.conv_repo.soft_delete(conversation)
        await self.db.commit()

    # ---- 对话主流程 -------------------------------------------------------

    async def chat(self, user_id: int, req: ChatRequest) -> ChatResponse:
        """处理一轮对话（带多轮记忆），非流式。"""
        conversation = await self._resolve_conversation(
            user_id, req.conversation_id, req.message
        )
        scopes = await self._resolve_kb_scopes(user_id, req) if req.use_kb else None
        client = await self._build_chat_client(
            user_id,
            org_id=req.org_id if req.use_kb and req.kb_scope in ("org", "both") else None,
        )
        history = await self._load_history(user_id, conversation.id)

        try:
            if req.use_kb:
                return await self._chat_with_kb(
                    user_id, req, conversation, client, history, scopes
                )
            return await self._chat_plain(
                user_id, req, conversation, client, history
            )
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - 模型调用失败统一回滚并转 502
            await self.db.rollback()
            logger.exception("对话调用失败 conversation_id=%s", conversation.id)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="模型调用失败，请检查模型配置",
            ) from exc

    async def chat_stream(
        self, user_id: int, req: ChatRequest
    ) -> AsyncIterator[dict]:
        """流式对话：产出结构化 SSE 事件 dict。

        事件类型保持阶段 5 的契约：status | sources | token | done | error | heartbeat。
        """
        try:
            conversation = await self._resolve_conversation(
                user_id, req.conversation_id, req.message
            )
            scopes = await self._resolve_kb_scopes(user_id, req) if req.use_kb else None
            client = await self._build_chat_client(
                user_id,
                org_id=req.org_id if req.use_kb and req.kb_scope in ("org", "both") else None,
            )
            history = await self._load_history(user_id, conversation.id)

            if req.use_kb:
                source = self._rag_events(
                    user_id, req, conversation, client, history, scopes
                )
            else:
                source = self._plain_events(
                    user_id, req, conversation, client, history
                )

            async for event in self._stream_with_heartbeat(source):
                yield event

        except HTTPException as exc:
            await self.db.rollback()
            yield {"type": "error", "data": {"message": exc.detail}}
        except Exception:  # noqa: BLE001 - 流式失败不抛栈，转为 error 事件
            await self.db.rollback()
            logger.exception("流式对话失败")
            yield {"type": "error", "data": {"message": "流式对话失败，请稍后重试"}}

    # ---- 非流式：两条 LCEL / LangGraph 路径 --------------------------------

    async def _chat_plain(
        self,
        user_id: int,
        req: ChatRequest,
        conversation: Conversation,
        client: ChatClient,
        history: list[BaseMessage],
    ) -> ChatResponse:
        """纯 LLM 对话路径（不使用知识库）。"""
        current = req.message
        if history and is_followup(req.message):
            current = await self._rewrite_followup(client, history, req.message)

        chain = self._build_chat_chain(client, SYSTEM_PROMPT, temperature=0.7)
        response = await chain.ainvoke({"history": history, "question": current})
        reply = content_to_text(response.content)
        if not reply:
            reply = "抱歉，模型没有返回有效内容，请稍后重试。"

        await self._persist(conversation.id, user_id, req.message, reply, None)
        return ChatResponse(conversation_id=conversation.id, reply=reply, sources=None)

    async def _chat_with_kb(
        self,
        user_id: int,
        req: ChatRequest,
        conversation: Conversation,
        client: ChatClient,
        history: list[BaseMessage],
        scopes: list[KnowledgeScope] | None = None,
    ) -> ChatResponse:
        """RAG 路径：LangGraph 状态机完成改写 / 检索 / 兜底 / 生成。"""
        retrieval = RetrievalService(self.db)
        folder = await retrieval.resolve_folder(user_id, req.folder_id, scopes)
        rewrite_chain = self._build_rewrite_chain(
            client, folder.description if folder else None
        )

        result = await run_rag_graph(
            retrieval=retrieval,
            chat_client=client,
            user_id=user_id,
            question=req.message,
            folder_id=req.folder_id,
            use_web=req.use_web,
            history=history,
            rewrite_chain=rewrite_chain,
            scopes=scopes,
        )

        reply = result.get("answer") or "抱歉，模型没有返回有效内容，请稍后重试。"
        sources: list[Source] = result.get("sources") or []
        snapshot = source_snapshot(sources) if sources else None
        await self._persist(conversation.id, user_id, req.message, reply, snapshot)
        return ChatResponse(
            conversation_id=conversation.id, reply=reply, sources=sources
        )

    # ---- 流式事件生成 -----------------------------------------------------

    async def _plain_events(
        self,
        user_id: int,
        req: ChatRequest,
        conversation: Conversation,
        client: ChatClient,
        history: list[BaseMessage],
    ) -> AsyncIterator[dict]:
        """普通对话的 SSE 事件流。"""
        current = req.message
        if history and is_followup(req.message):
            current = await self._rewrite_followup(client, history, req.message)

        chain = self._build_chat_chain(client, SYSTEM_PROMPT, temperature=0.7)
        yield {"type": "status", "data": {"stage": "generating"}}

        parts: list[str] = []
        usage = None
        async for chunk in chain.astream({"history": history, "question": current}):
            chunk_usage = usage_to_dict(chunk)
            if chunk_usage is not None:
                usage = chunk_usage
            text = content_to_text(chunk.content)
            if text:
                parts.append(text)
                yield {"type": "token", "data": {"text": text}}

        reply = "".join(parts) or "抱歉，模型没有返回有效内容，请稍后重试。"
        await self._persist(conversation.id, user_id, req.message, reply, None)
        yield {
            "type": "done",
            "data": {"conversation_id": conversation.id, "usage": usage},
        }

    async def _rag_events(
        self,
        user_id: int,
        req: ChatRequest,
        conversation: Conversation,
        client: ChatClient,
        history: list[BaseMessage],
        scopes: list[KnowledgeScope] | None = None,
    ) -> AsyncIterator[dict]:
        """RAG 路径的 SSE 事件流：LangGraph 的 updates 发 sources，messages 发 token。"""
        yield {"type": "status", "data": {"stage": "retrieving"}}

        retrieval = RetrievalService(self.db)
        folder = await retrieval.resolve_folder(user_id, req.folder_id, scopes)
        rewrite_chain = self._build_rewrite_chain(
            client, folder.description if folder else None
        )

        graph = build_rag_graph(
            retrieval=retrieval,
            chat_client=client,
            user_id=user_id,
            folder_id=req.folder_id,
            use_web=req.use_web,
            history=history,
            rewrite_chain=rewrite_chain,
            scopes=scopes,
        )

        final_answer = ""
        final_sources: list[Source] = []
        usage = None
        sources_emitted = False

        async for mode, chunk in graph.astream(
            {
                "question": req.message,
                "query": req.message,
                "history": history,
                "folder_id": req.folder_id,
                "use_web": req.use_web,
            },
            stream_mode=["updates", "messages"],
        ):
            if mode == "updates":
                for node, delta in (chunk or {}).items():
                    if not isinstance(delta, dict):
                        continue

                    if node == "retrieve" and delta.get("rejected"):
                        # 知识库低相关且允许联网时，先告知前端进入联网阶段
                        if req.use_web:
                            yield {
                                "type": "status",
                                "data": {"stage": "web_searching"},
                            }

                    if node in ("retrieve", "web_search") and "sources" in delta:
                        node_sources = delta.get("sources") or []
                        if node_sources:
                            # 记录最终 sources，供结束时落库快照
                            final_sources = node_sources
                            # 检索失败时先不发空 sources，等 reject 节点统一发
                            if not sources_emitted:
                                sources_emitted = True
                                yield {
                                    "type": "sources",
                                    "data": {
                                        "sources": [
                                            s.model_dump() for s in node_sources
                                        ]
                                    },
                                }
                                yield {
                                    "type": "status",
                                    "data": {
                                        "stage": "reading",
                                        "count": len(node_sources),
                                    },
                                }

                    if node == "reject":
                        sources_emitted = True
                        final_sources = []
                        yield {"type": "sources", "data": {"sources": []}}

                    if node in ("generate", "reject"):
                        final_answer = delta.get("answer") or final_answer
                        final_sources = delta.get("sources") or final_sources
                        usage = delta.get("usage") or usage

                    if node == "reject" and delta.get("answer"):
                        # 拒答不经过 LLM，不存在 message chunk，这里补一个 token
                        yield {"type": "token", "data": {"text": delta["answer"]}}

            elif mode == "messages":
                message_chunk, metadata = chunk
                # 只转发生成节点的 token；改写节点的输出不能泄漏给用户
                if metadata.get("langgraph_node") != "generate":
                    continue
                text = content_to_text(message_chunk.content)
                if text:
                    yield {"type": "token", "data": {"text": text}}

        final_answer = final_answer or "抱歉，模型没有返回有效内容，请稍后重试。"
        snapshot = source_snapshot(final_sources) if final_sources else None
        await self._persist(
            conversation.id, user_id, req.message, final_answer, snapshot
        )
        yield {
            "type": "done",
            "data": {"conversation_id": conversation.id, "usage": usage},
        }

    async def _stream_with_heartbeat(
        self, source: AsyncIterator[dict]
    ) -> AsyncIterator[dict]:
        """在事件流上叠加心跳：超过 interval 秒没有事件就发 heartbeat。"""
        queue: asyncio.Queue = asyncio.Queue()

        async def producer() -> None:
            try:
                async for event in source:
                    await queue.put(("event", event))
            except Exception as exc:  # noqa: BLE001 - 透传给主协程统一处理
                await queue.put(("error", exc))
            finally:
                await queue.put(("end", None))

        task = asyncio.create_task(producer())
        try:
            while True:
                try:
                    kind, payload = await asyncio.wait_for(
                        queue.get(), timeout=_HEARTBEAT_INTERVAL
                    )
                except asyncio.TimeoutError:
                    yield {"type": "heartbeat", "data": {}}
                    continue
                if kind == "end":
                    break
                if kind == "error":
                    raise payload
                yield payload
        finally:
            if not task.done():
                task.cancel()

    # ---- LangChain 链构建 -------------------------------------------------

    @staticmethod
    def _build_chat_chain(
        client: ChatClient, system_prompt: str, temperature: float
    ):
        """Prompt → ChatModel 的 LCEL 链，返回 AIMessage / AIMessageChunk。"""
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", system_prompt),
                MessagesPlaceholder("history"),
                ("human", "{question}"),
            ]
        )
        return prompt | client.as_runnable().bind(temperature=temperature)

    @staticmethod
    def _build_rewrite_chain(client: ChatClient, context_note: str | None = None):
        """追问改写链：Prompt → ChatModel → StrOutputParser。"""
        system = REWRITE_SYSTEM
        if context_note:
            # 文件夹描述来自用户输入，可能含 {}；ChatPromptTemplate 会把它当变量解析，
            # 这里转义后再拼接，避免模板解析报错或被注入额外变量。
            safe_note = context_note.replace("{", "{{").replace("}", "}}")
            system += f"\n\n当前检索范围的领域背景：{safe_note}"
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", system),
                MessagesPlaceholder("history"),
                ("human", "{question}"),
            ]
        )
        return prompt | client.as_runnable().bind(temperature=0.0) | StrOutputParser()

    # ---- 记忆 / 持久化 / 客户端 -------------------------------------------

    async def _load_history(
        self, user_id: int, conversation_id: int
    ) -> list[BaseMessage]:
        """读取最近 N 条消息并转成 LangChain 消息，用 trim_messages 裁剪窗口。"""
        rows = await self.msg_repo.list_recent(
            user_id, conversation_id, MEMORY_LIMIT
        )
        messages = [m for m in (_to_lc_message(row) for row in rows) if m is not None]
        if not messages:
            return []

        # token_counter=len 表示按「消息条数」裁剪；换成模型对象即按 token 裁剪
        return trim_messages(
            messages,
            max_tokens=MEMORY_LIMIT,
            token_counter=len,
            strategy="last",
            start_on="human",
            include_system=False,
        )

    async def _persist(
        self,
        conversation_id: int,
        user_id: int,
        raw_message: str,
        reply: str,
        sources: dict | None,
    ) -> None:
        """落库一轮问答（用户原始消息 + 助手回复），同一事务提交。"""
        await self.msg_repo.add(
            conversation_id, user_id, MessageRole.HUMAN.value, raw_message, None
        )
        await self.msg_repo.add(
            conversation_id, user_id, MessageRole.AI.value, reply, sources
        )
        # 刷新会话 updated_at，保证会话列表按最近活跃排序
        await self.conv_repo.touch(user_id, conversation_id)
        await self.db.commit()

    async def _resolve_kb_scopes(
        self, user_id: int, req: ChatRequest
    ) -> list[KnowledgeScope]:
        """解析并校验问答使用的知识库范围（个人 / 组织 / 两者）。"""
        if req.kb_scope == "personal":
            return [KnowledgeScope.personal(user_id)]
        if req.org_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="使用组织知识库时必须指定 org_id",
            )
        # 实时校验成员身份，被移除成员无法再检索组织知识库
        await OrganizationService(self.db).require_member(req.org_id, user_id)
        org_scope = KnowledgeScope.organization(req.org_id)
        if req.kb_scope == "org":
            return [org_scope]
        return [KnowledgeScope.personal(user_id), org_scope]

    async def _build_chat_client(
        self, user_id: int, org_id: int | None = None
    ) -> ChatClient:
        """构建 Chat 客户端：个人默认配置 → 组织默认配置（若适用）→ 系统默认。"""
        settings = get_settings()
        repo = ModelConfigRepo(self.db)
        config = await repo.get_default(user_id)
        if not (config is not None and config.base_url and config.api_key_encrypted and config.model_name):
            config = await repo.get_default(user_id, org_id) if org_id is not None else None
        if config is not None and config.base_url and config.api_key_encrypted and config.model_name:
            return ChatClient(
                base_url=config.base_url,
                api_key=decrypt_secret(config.api_key_encrypted),
                model=config.model_name,
                stream_usage=settings.LLM_STREAM_USAGE,
            )

        if settings.DEFAULT_LLM_BASE_URL and settings.DEFAULT_LLM_API_KEY and settings.DEFAULT_LLM_MODEL:
            return ChatClient(
                base_url=settings.DEFAULT_LLM_BASE_URL,
                api_key=settings.DEFAULT_LLM_API_KEY,
                model=settings.DEFAULT_LLM_MODEL,
                stream_usage=settings.LLM_STREAM_USAGE,
            )

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请先在「模型配置」中创建并设默认的 Chat 模型，或在 .env 配置系统默认模型",
        )

    async def _resolve_conversation(
        self, user_id: int, conversation_id: int | None, first_message: str
    ) -> Conversation:
        """解析目标会话：为空则新建（标题取首条消息截断），否则校验归属。"""
        if conversation_id is None:
            title = first_message.strip().replace("\n", " ")[:30] or "新对话"
            return await self.conv_repo.create(user_id, title)
        return await self._require_owned_conversation(user_id, conversation_id)

    async def _require_owned_conversation(
        self, user_id: int, conversation_id: int
    ) -> Conversation:
        """校验会话存在且归属当前用户，否则抛 404。"""
        conversation = await self.conv_repo.get_owned(user_id, conversation_id)
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在"
            )
        return conversation

    async def _rewrite_followup(
        self,
        client: ChatClient,
        history: list[BaseMessage],
        question: str,
        context_note: str | None = None,
    ) -> str:
        """调用 LLM 把指代不明的追问改写为独立问题。"""
        chain = self._build_rewrite_chain(client, context_note)
        rewritten = await chain.ainvoke({"history": history, "question": question})
        return (rewritten or question).strip() or question

    # ---- 兼容旧测试 / 旧调用方的静态工具 ---------------------------------

    @staticmethod
    def _build_sources_and_context(hits) -> tuple[list[Source], str]:
        """兼容旧接口：引用溯源组装。"""
        return build_kb_sources_and_context(hits)

    @staticmethod
    def _build_web_sources_and_context(
        results: list[WebResult],
    ) -> tuple[list[Source], str]:
        """兼容旧接口：联网来源组装。"""
        return build_web_sources_and_context(results)

    @staticmethod
    def _source_snapshot(sources: list[Source]) -> dict:
        """兼容旧接口：落库快照。"""
        return source_snapshot(sources)
