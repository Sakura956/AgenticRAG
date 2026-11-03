"""会话路由：列表 / 创建 / 消息 / 删除。"""
from fastapi import APIRouter, Depends, status

from app.runtime.deps import DBSession, get_current_user
from app.service.chat_service import ChatService
from app.types.auth import UserResponse
from app.types.chat import ChatMessageResponse
from app.types.conversation import ConversationCreate, ConversationResponse

router = APIRouter(prefix="/conversations", tags=["会话"])


@router.get("", response_model=list[ConversationResponse], summary="会话列表")
async def list_conversations(
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> list[ConversationResponse]:
    """列出当前用户的全部会话。"""
    return await ChatService(db).list_conversations(user.id)


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建会话",
)
async def create_conversation(
    req: ConversationCreate,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> ConversationResponse:
    """创建会话。"""
    return await ChatService(db).create_conversation(user.id, req)


@router.get(
    "/{conversation_id}/messages",
    response_model=list[ChatMessageResponse],
    summary="会话消息列表",
)
async def list_messages(
    conversation_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> list[ChatMessageResponse]:
    """查询某会话的全部消息（校验归属）。"""
    return await ChatService(db).get_messages(user.id, conversation_id)


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除会话",
)
async def delete_conversation(
    conversation_id: int,
    db: DBSession,
    user: UserResponse = Depends(get_current_user),
) -> None:
    """软删除会话。"""
    await ChatService(db).delete_conversation(user.id, conversation_id)