"""聊天业务逻辑：会话 CRUD + 对话（多轮记忆；阶段 5 增加 SSE 流式）。

非流式 chat() 与流式 chat_stream() 复用同一套会话解析、记忆读取、模型构建、
检索与会话落库逻辑，仅在「如何产出答案」上不同。
"""
import asyncio
import logging
from collections.abc import AsyncIterator

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import get_settings
from app.repo.chat_message_repo import ChatMessageRepo
from app.repo.conversation_repo import ConversationRepo
from app.repo.crypto import decrypt_secret
from app.repo.llm_client import ChatClient
from app.repo.model_config_repo import ModelConfigRepo
from app.repo.models import ChatMessage, Conversation
from app.service.retrieval_service import RetrievalService
from app.service.web_search_service import WebSearchService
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

# 通用系统提示词
_SYSTEM_PROMPT = "你是一个乐于助人的智能助手，请用简洁、准确的中文回答用户的问题。"

# RAG（使用知识库）系统提示词：强制按来源标注，杜绝编造
_SYSTEM_PROMPT_RAG = (
    "你是一个知识库问答助手。请只根据下面给出的「参考资料」回答用户问题。\n"
    "要求：\n"
    "1. 答案中的每个关键陈述都要标注来源编号，例如 [1]、[2]。\n"
    "2. 参考资料中没有依据的内容，必须明确说「不知道」，不要编造。\n"
    "3. 用简洁、准确的中文回答。"
)

# 联网兜底系统提示词：知识库低相关时，只依据网络搜索结果作答并标注来源
_SYSTEM_PROMPT_WEB = (
    "你是一个联网问答助手。知识库中没有找到相关依据，下面是联网检索到的结果。\n"
    "要求：\n"
    "1. 只根据「网络搜索结果」回答，答案中的每个关键陈述都要标注来源编号，例如 [1]。\n"
    "2. 搜索结果不足以回答时，必须明确说「不知道」，不要编造。\n"
    "3. 用简洁、准确的中文回答。"
)

# sources 中 excerpt 的最大字符数（截断避免引用面板过长）
_EXCERPT_LIMIT = 200

# RAG 低相关 / 空结果时的统一拒答话术（不调用 LLM 编造）
_REJECT_ANSWER = "抱歉，知识库中没有找到与您问题相关的依据，我无法可靠地回答。"

# 追问改写系统提示词
_REWRITE_SYSTEM = (
    "你是一个问题改写器。请结合对话历史，把用户最新这条指代不明的问题改写成一个"
    "意思完整、不依赖上下文、可以独立理解的问题。只输出改写后的问题本身，"
    "不要加任何解释、引号或多余标点。"
)

# 判定「指代追问」的高频指示词
_FOLLOWUP_INDICATORS = (
    "那", "这", "它", "他", "她", "他们", "它们", "再", "还有",
    "然后", "详细", "继续", "比如", "例如", "为什么", "怎么",
)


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


def _to_openai_role(role: str) -> str:
    """把内部角色映射为 OpenAI 兼容角色名。"""
    return {
        MessageRole.HUMAN.value: "user",
        MessageRole.AI.value: "assistant",
        MessageRole.SYSTEM.value: "system",
    }.get(role, "user")


def _is_followup(message: str) -> bool:
    """用轻量启发式判断当前消息是否为「指代不明 / 依赖上下文的追问」。

    规则：消息较短（≤30 字），且以高频指示词开头（如「那」「这」「再」「继续」）。
    其余情况一律不追改，避免把「你好」「谢谢」这类独立短句误判为追问。
    """
    text = message.strip()
    if not text or len(text) > 30:
        return False
    return text.startswith(_FOLLOWUP_INDICATORS)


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
        """处理一轮纯 LLM 对话（带多轮记忆），非流式。"""
        conversation = await self._resolve_conversation(user_id, req.conversation_id, req.message)

        # 1) 构建 Chat 客户端：优先用户默认配置，缺省回退系统默认模型
        client = await self._build_chat_client(user_id)

        # 2) 读取多轮记忆（不含本条新消息）
        history = await self.msg_repo.list_recent(user_id, conversation.id, MEMORY_LIMIT)
        history_msgs = [
            {"role": _to_openai_role(m.role), "content": m.content}
            for m in history
            if m.role in (MessageRole.HUMAN.value, MessageRole.AI.value)
        ]

        try:
            if req.use_kb:
                return await self._chat_with_kb(user_id, req, conversation, client, history_msgs)
            return await self._chat_plain(user_id, req, conversation, client, history_msgs)
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - 模型调用失败统一回滚并转 502
            await self.db.rollback()
            logger.exception("对话调用失败 conversation_id=%s", conversation.id)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail="模型调用失败，请检查模型配置"
            ) from exc

    async def chat_stream(
        self, user_id: int, req: ChatRequest
    ) -> AsyncIterator[dict]:
        """流式对话（阶段 5）：产出结构化 SSE 事件 dict，由路由层格式化为 SSE 文本。

        事件类型：status | sources | token | done | error | heartbeat。
        流程遵循「一次检索、一次 LLM 调用、双路输出」：
        - 流开始前先发 status（retrieving）；
        - 检索完成后、第一个 token 之前发 sources；
        - 再流式产出 token；
        - 结束发 done（含 usage，如有）。
        """
        try:
            conversation = await self._resolve_conversation(
                user_id, req.conversation_id, req.message
            )
            client = await self._build_chat_client(user_id)

            history = await self.msg_repo.list_recent(
                user_id, conversation.id, MEMORY_LIMIT
            )
            history_msgs = [
                {"role": _to_openai_role(m.role), "content": m.content}
                for m in history
                if m.role in (MessageRole.HUMAN.value, MessageRole.AI.value)
            ]

            if req.use_kb:
                # 1) 先发检索状态
                yield {"type": "status", "data": {"stage": "retrieving"}}

                retrieval = RetrievalService(self.db)
                folder = await retrieval.resolve_folder(user_id, req.folder_id)
                folder_desc = folder.description if folder else None

                # 追问改写（注入文件夹领域背景）
                current = req.message
                if history_msgs and _is_followup(req.message):
                    current = await self._rewrite_followup(
                        client, history_msgs, req.message, context_note=folder_desc
                    )

                # 2) 检索（一次）
                outcome = await retrieval.search(user_id, current, req.folder_id)
                if outcome.rejected:
                    # 阶段 7：仅当用户开启「联网兜底」开关时才尝试联网搜索
                    if req.use_web:
                        yield {"type": "status", "data": {"stage": "web_searching"}}
                        web_results = await WebSearchService().search(current)
                        if web_results:
                            web_sources, web_context = self._build_web_sources_and_context(web_results)
                            yield {
                                "type": "sources",
                                "data": {"sources": [s.model_dump() for s in web_sources]},
                            }
                            yield {
                                "type": "status",
                                "data": {"stage": "reading", "count": len(web_sources)},
                            }
                            llm_messages = [
                                {
                                    "role": "system",
                                    "content": _SYSTEM_PROMPT_WEB + "\n\n网络搜索结果：\n" + web_context,
                                }
                            ]
                            llm_messages += history_msgs
                            llm_messages.append({"role": "user", "content": current})
                            async for event in self._stream_generate(
                                client,
                                llm_messages,
                                conversation.id,
                                user_id,
                                req.message,
                                self._source_snapshot(web_sources),
                                temperature=0.5,
                            ):
                                yield event
                            return

                    # 联网关闭 / 无结果 → 固定拒答，不编造
                    reply = _REJECT_ANSWER
                    await self._persist(
                        conversation.id, user_id, req.message, reply, None
                    )
                    yield {"type": "sources", "data": {"sources": []}}
                    yield {"type": "token", "data": {"text": reply}}
                    yield {
                        "type": "done",
                        "data": {"conversation_id": conversation.id, "usage": None},
                    }
                    return

                sources, context_block = self._build_sources_and_context(outcome.hits)
                # 检索完成后立即推送 sources（早于第一个 token）
                yield {
                    "type": "sources",
                    "data": {"sources": [s.model_dump() for s in sources]},
                }
                yield {
                    "type": "status",
                    "data": {"stage": "reading", "count": len(sources)},
                }

                llm_messages = [
                    {
                        "role": "system",
                        "content": _SYSTEM_PROMPT_RAG + "\n\n参考资料：\n" + context_block,
                    }
                ]
                llm_messages += history_msgs
                llm_messages.append({"role": "user", "content": current})

                snapshot = self._source_snapshot(sources)
                async for event in self._stream_generate(
                    client,
                    llm_messages,
                    conversation.id,
                    user_id,
                    req.message,
                    snapshot,
                    temperature=0.5,
                ):
                    yield event
                return

            # 非知识库路径：与阶段 3 一致，只是改为流式
            current = req.message
            if history_msgs and _is_followup(req.message):
                current = await self._rewrite_followup(client, history_msgs, req.message)

            llm_messages = [{"role": "system", "content": _SYSTEM_PROMPT}]
            llm_messages += history_msgs
            llm_messages.append({"role": "user", "content": current})

            yield {"type": "status", "data": {"stage": "generating"}}
            async for event in self._stream_generate(
                client,
                llm_messages,
                conversation.id,
                user_id,
                req.message,
                None,
                temperature=0.7,
            ):
                yield event

        except HTTPException as exc:
            await self.db.rollback()
            yield {"type": "error", "data": {"message": exc.detail}}
        except Exception:  # noqa: BLE001 - 流式失败不抛栈，转为 error 事件
            await self.db.rollback()
            logger.exception("流式对话失败")
            yield {"type": "error", "data": {"message": "流式对话失败，请稍后重试"}}

    async def _chat_plain(
        self,
        user_id: int,
        req: ChatRequest,
        conversation: Conversation,
        client: ChatClient,
        history_msgs: list[dict],
    ) -> ChatResponse:
        """纯 LLM 对话路径（不使用知识库），与阶段 3 逻辑一致。"""
        # 追问改写
        current = req.message
        if history_msgs and _is_followup(req.message):
            current = await self._rewrite_followup(client, history_msgs, req.message)

        llm_messages = [{"role": "system", "content": _SYSTEM_PROMPT}]
        llm_messages += history_msgs
        llm_messages.append({"role": "user", "content": current})

        reply = await client.complete(llm_messages, temperature=0.7)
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
        history_msgs: list[dict],
    ) -> ChatResponse:
        """RAG 路径：检索知识库 → 组装带来源上下文 → 生成答案 + 引用溯源。"""
        retrieval = RetrievalService(self.db)

        # 1) 校验检索范围（文件夹归属），并取出 description 用于改写注入
        folder = await retrieval.resolve_folder(user_id, req.folder_id)
        folder_desc = folder.description if folder else None

        # 2) 追问改写（把文件夹领域背景拼入改写 Prompt）
        current = req.message
        if history_msgs and _is_followup(req.message):
            current = await self._rewrite_followup(
                client, history_msgs, req.message, context_note=folder_desc
            )

        # 3) 双路召回 + 融合
        outcome = await retrieval.search(user_id, current, req.folder_id)

        # 低相关 / 空结果兜底（阶段 7）：用户开启联网开关时才尝试搜索，否则直接拒答
        if outcome.rejected:
            if req.use_web:
                web_answer = await self._try_web_answer(
                    user_id,
                    conversation.id,
                    req.message,
                    client,
                    history_msgs,
                    current,
                )
                if web_answer is not None:
                    return web_answer

            reply = _REJECT_ANSWER
            await self._persist(conversation.id, user_id, req.message, reply, None)
            return ChatResponse(conversation_id=conversation.id, reply=reply, sources=[])

        # 4) 组装带 [n] 编号的来源上下文
        sources, context_block = self._build_sources_and_context(outcome.hits)

        llm_messages = [
            {"role": "system", "content": _SYSTEM_PROMPT_RAG + "\n\n参考资料：\n" + context_block}
        ]
        llm_messages += history_msgs
        llm_messages.append({"role": "user", "content": current})

        reply = await client.complete(llm_messages, temperature=0.5)
        if not reply:
            reply = "抱歉，模型没有返回有效内容，请稍后重试。"

        # 落库 sources 快照（编号字符串 → 映射，JSON 存储）
        snapshot = self._source_snapshot(sources)
        await self._persist(conversation.id, user_id, req.message, reply, snapshot)
        return ChatResponse(conversation_id=conversation.id, reply=reply, sources=sources)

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

    async def _stream_generate(
        self,
        client: ChatClient,
        llm_messages: list[dict],
        conversation_id: int,
        user_id: int,
        raw_message: str,
        sources_snapshot: dict | None,
        temperature: float,
    ) -> AsyncIterator[dict]:
        """流式生成 token 事件；结束后落库并发 done；异常时回滚并发 error。"""
        parts: list[str] = []
        usage = None
        try:
            async for kind, payload, chunk_usage in self._iter_with_heartbeat(
                client.stream_complete(llm_messages, temperature)
            ):
                if kind == "heartbeat":
                    yield {"type": "heartbeat", "data": {}}
                    continue
                parts.append(payload)
                if chunk_usage:
                    usage = chunk_usage
                yield {"type": "token", "data": {"text": payload}}

            reply = "".join(parts) or "抱歉，模型没有返回有效内容，请稍后重试。"
            await self._persist(
                conversation_id, user_id, raw_message, reply, sources_snapshot
            )
            yield {
                "type": "done",
                "data": {"conversation_id": conversation_id, "usage": usage},
            }
        except Exception:  # noqa: BLE001 - 已发出的 token 无法撤回，仅通知错误
            await self.db.rollback()
            logger.exception("流式生成失败 conversation_id=%s", conversation_id)
            yield {"type": "error", "data": {"message": "生成失败，请稍后重试"}}

    async def _iter_with_heartbeat(
        self, aiter: AsyncIterator[tuple[str, dict | None]], interval: float = 15.0
    ) -> AsyncIterator[tuple[str, str | None, dict | None]]:
        """把 LLM 的 (text, usage) 流包装为 (kind, payload, usage) 事件流。

        用后台 producer 任务消费上游流写入队列；主协程从队列取，
        超过 interval 秒无新片段则产出 heartbeat，避免空闲期被代理断开。
        """
        queue: asyncio.Queue = asyncio.Queue()

        async def producer() -> None:
            try:
                async for text, usage in aiter:
                    await queue.put(("token", text, usage))
            except Exception as exc:  # noqa: BLE001 - 透传给主协程统一处理
                await queue.put(("error", exc, None))
            finally:
                await queue.put(("end", None, None))

        task = asyncio.create_task(producer())
        try:
            while True:
                try:
                    kind, payload, usage = await asyncio.wait_for(
                        queue.get(), timeout=interval
                    )
                except asyncio.TimeoutError:
                    yield ("heartbeat", None, None)
                    continue
                if kind == "end":
                    break
                if kind == "error":
                    raise payload
                yield (kind, payload, usage)
        finally:
            if not task.done():
                task.cancel()

    @staticmethod
    def _build_sources_and_context(hits) -> tuple[list[Source], str]:
        """把融合后的命中转成 sources 列表 + 拼给 LLM 的上下文块。"""
        sources: list[Source] = []
        lines: list[str] = []
        for i, hit in enumerate(hits, start=1):
            excerpt = hit.content.strip().replace("\n", " ")
            if len(excerpt) > _EXCERPT_LIMIT:
                excerpt = excerpt[:_EXCERPT_LIMIT] + "…"
            sources.append(
                Source(
                    index=i,
                    document_id=hit.document_id,
                    filename=hit.filename,
                    chunk_index=hit.chunk_index,
                    excerpt=excerpt,
                    score=round(hit.rrf_score, 6) if hit.rrf_score else None,
                )
            )
            lines.append(f"[{i}] ({hit.filename} #{hit.chunk_index}) {excerpt}")
        return sources, "\n".join(lines)

    @staticmethod
    def _build_web_sources_and_context(
        results: list[WebResult],
    ) -> tuple[list[Source], str]:
        """把联网结果转成 sources 列表（source_type="web"）+ 拼给 LLM 的上下文块。"""
        sources: list[Source] = []
        lines: list[str] = []
        for i, item in enumerate(results, start=1):
            excerpt = item.content.strip().replace("\n", " ")
            if len(excerpt) > _EXCERPT_LIMIT:
                excerpt = excerpt[:_EXCERPT_LIMIT] + "…"
            sources.append(
                Source(
                    index=i,
                    source_type="web",
                    filename=item.title,
                    excerpt=excerpt,
                    score=item.score,
                    url=item.url,
                )
            )
            lines.append(f"[{i}] ({item.title} {item.url}) {excerpt}")
        return sources, "\n".join(lines)

    @staticmethod
    def _source_snapshot(sources: list[Source]) -> dict:
        """把 sources 转成落库快照（编号字符串 → 精简映射，JSON 存储）。"""
        return {
            str(s.index): {
                "source_type": s.source_type,
                "filename": s.filename,
                "document_id": s.document_id,
                "chunk_index": s.chunk_index,
                "excerpt": s.excerpt,
                "url": s.url,
            }
            for s in sources
        }

    async def _try_web_answer(
        self,
        user_id: int,
        conversation_id: int,
        raw_message: str,
        client: ChatClient,
        history_msgs: list[dict],
        current: str,
    ) -> ChatResponse | None:
        """知识库低相关时的联网兜底：网络结果作为补充上下文二次生成。

        返回 None 表示联网不可用 / 无结果 / 生成失败，交由调用方走固定拒答。
        """
        results = await WebSearchService().search(current)
        if not results:
            return None

        sources, context_block = self._build_web_sources_and_context(results)
        llm_messages = [
            {
                "role": "system",
                "content": _SYSTEM_PROMPT_WEB + "\n\n网络搜索结果：\n" + context_block,
            }
        ]
        llm_messages += history_msgs
        llm_messages.append({"role": "user", "content": current})

        reply = await client.complete(llm_messages, temperature=0.5)
        if not reply:
            return None

        await self._persist(
            conversation_id, user_id, raw_message, reply, self._source_snapshot(sources)
        )
        return ChatResponse(conversation_id=conversation_id, reply=reply, sources=sources)

    # ---- 内部辅助 ---------------------------------------------------------

    async def _build_chat_client(self, user_id: int) -> ChatClient:
        """构建 Chat 客户端：优先用户默认配置，缺省回退系统默认模型。"""
        config = await ModelConfigRepo(self.db).get_default(user_id)
        if config is not None and config.base_url and config.api_key_encrypted and config.model_name:
            return ChatClient(
                base_url=config.base_url,
                api_key=decrypt_secret(config.api_key_encrypted),
                model=config.model_name,
            )

        settings = get_settings()
        if settings.DEFAULT_LLM_BASE_URL and settings.DEFAULT_LLM_API_KEY and settings.DEFAULT_LLM_MODEL:
            return ChatClient(
                base_url=settings.DEFAULT_LLM_BASE_URL,
                api_key=settings.DEFAULT_LLM_API_KEY,
                model=settings.DEFAULT_LLM_MODEL,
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
        history_msgs: list[dict],
        question: str,
        context_note: str | None = None,
    ) -> str:
        """调用 LLM 把指代不明的追问改写为独立问题（阶段 4 RAG 复用同一逻辑）。

        context_note 可选，用于把检索范围（文件夹描述）的领域背景拼入改写 Prompt。
        """
        system = _REWRITE_SYSTEM
        if context_note:
            system += f"\n\n当前检索范围的领域背景：{context_note}"

        messages = [{"role": "system", "content": system}]
        messages += history_msgs
        messages.append({"role": "user", "content": question})
        rewritten = await client.complete(messages, temperature=0.0)
        return (rewritten or question).strip() or question