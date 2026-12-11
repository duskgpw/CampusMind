"""会话与消息端点（API_SPECIFICATION.md §4.1 / §4.2；C-ROUTER-WIRING@1 chat 行）。

包络约定（Team Leader 契约澄清）：正常响应由端点自行返回 Envelope（T1 main.py 无自动
包装中间件，错误路径只 raise AppError）；POST messages 的 stream=true 是唯一例外——
返回 SSE 事件流（StreamingResponse），不加包络。
"""

import uuid

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_tenant, get_current_user
from app.common.exceptions import BadRequestError
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.core.redis import get_redis
from app.models import Tenant, User
from app.modules.chat import service
from app.modules.chat.schemas import (
    ChatMessageData,
    ConversationCreate,
    ConversationDetailOut,
    ConversationOut,
    ConversationUpdate,
    MessageCreate,
    MessageOut,
)
from app.modules.quotas.service import QuotaService

router = APIRouter(prefix="/api/v1/conversations", tags=["chat"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("", response_model=Envelope[PageData[ConversationOut]])
async def list_conversations(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[PageData[ConversationOut]]:
    """分页获取本人历史会话列表（按 last_message_at DESC）。"""
    total = await service.count_conversations(session, current_user.id)
    items = await service.list_conversations(session, current_user.id, page, page_size)
    data = PageData(
        items=[ConversationOut.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.post("", response_model=Envelope[ConversationOut])
async def create_conversation(
    payload: ConversationCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
) -> Envelope[ConversationOut]:
    conversation = await service.create_conversation(
        session, tenant.id, current_user.id, payload.title
    )
    return Envelope(
        message="会话创建成功",
        data=ConversationOut.model_validate(conversation),
        request_id=_request_id(request),
    )


@router.get("/{conversation_id}", response_model=Envelope[ConversationDetailOut])
async def get_conversation(
    conversation_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[ConversationDetailOut]:
    """会话详情：严格归属校验，messages 按 created_at 正序全量返回（含 citations）。"""
    conversation = await service.get_owned_conversation(session, conversation_id, current_user)
    messages = await service.list_messages(session, conversation.id)
    data = ConversationDetailOut.model_validate(conversation)
    data.messages = [MessageOut.model_validate(message) for message in messages]
    return Envelope(data=data, request_id=_request_id(request))


@router.patch("/{conversation_id}", response_model=Envelope[ConversationOut])
async def rename_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[ConversationOut]:
    conversation = await service.rename_conversation(
        session, conversation_id, current_user, payload.title
    )
    return Envelope(
        message="会话已重命名",
        data=ConversationOut.model_validate(conversation),
        request_id=_request_id(request),
    )


@router.delete("/{conversation_id}", response_model=Envelope)
async def delete_conversation(
    conversation_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope:
    await service.delete_conversation(session, conversation_id, current_user)
    return Envelope(
        message="会话已删除",
        data={"id": str(conversation_id)},
        request_id=_request_id(request),
    )


@router.post("/{conversation_id}/messages", response_model=Envelope[ChatMessageData])
async def post_message(
    conversation_id: uuid.UUID,
    payload: MessageCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
    redis: Redis = Depends(get_redis),
) -> Envelope[ChatMessageData] | StreamingResponse:
    """发送消息：stream=true 返回五类事件帧 SSE 流；stream=false 返回标准包络。"""
    conversation = await service.get_owned_conversation(session, conversation_id, current_user)
    # 输入长度上限由租户配额策略决定：必须在 SSE 流开始前校验，超限直接 400 标准包络
    quota = QuotaService(session, redis, str(tenant.id))
    max_input_chars = await quota.get_max_input_chars(current_user.role)
    if len(payload.content) > max_input_chars:
        raise BadRequestError(f"消息长度超出上限（{max_input_chars} 字），请精简后重试")
    # 限流与配额校验必须在 SSE 流开始前完成：429 才能由全局异常处理器返回标准包络
    await service.precheck_message(session=session, redis=redis, tenant=tenant, user=current_user)
    if payload.stream:
        return StreamingResponse(
            service.stream_chat_message(
                session=session,
                redis=redis,
                tenant=tenant,
                user=current_user,
                conversation=conversation,
                payload=payload,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    data = await service.send_message(
        session=session,
        redis=redis,
        tenant=tenant,
        user=current_user,
        conversation=conversation,
        payload=payload,
    )
    return Envelope(data=data, request_id=_request_id(request))