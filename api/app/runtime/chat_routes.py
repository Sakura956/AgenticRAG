"""聊天路由：非流式对话（阶段 4）+ SSE 流式对话（阶段 5）。"""
import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.runtime.deps import DBSession, get_current_user
from app.service.chat_service import ChatService
from app.types.auth import UserResponse
from app.types.chat import ChatRequest, ChatResponse

router = APIRouter(prefix="/chat", tags=["对话"])


def _sse_event(event: dict) -> str:
    """把结构化事件格式化为一条 SSE 消息（event + data）。

    事件类型由 event 字段标明，前端按类型分派渲染（sources 先到、token 逐字追加）。
    """
    data = json.dumps(event.get("data") or {}, ensure_ascii=False)
    return f"event: {event['type']}\ndata: {data}\n\n"


@router.post("", response_model=ChatResponse, summary="发起对话（非流式）")
async def chat(
    req: ChatRequest,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> ChatResponse:
    """处理一轮对话（可走 RAG），带多轮记忆，非流式返回。"""
    return await ChatService(db).chat(user.id, req)


@router.post("/stream", summary="发起对话（SSE 流式）")
async def chat_stream(
    req: ChatRequest,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> StreamingResponse:
    """SSE 流式返回：status → sources → token* → done（异常时 error）。"""
    service = ChatService(db)

    async def event_generator():
        async for event in service.chat_stream(user.id, req):
            yield _sse_event(event)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # 关闭 Nginx 等代理的缓冲，保证事件即时到达前端
            "X-Accel-Buffering": "no",
        },
    )
