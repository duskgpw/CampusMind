"""对话编排服务（API_SPECIFICATION.md §4.1 / §4.2、C-CHAT-SSE@1）。

stream=true 链路：限流+配额前置校验（流开始前抛 429 走标准包络）→ 意图路由 →
落库用户消息 → meta 帧 → 受控检索 → citations 帧 → 内置工具 → Skill 流式生成
（delta 帧）→ 记账落库 → 首轮标题生成 → done 帧。
客户端断开（asyncio.CancelledError）时终止上游流、持久化已生成部分内容（不写 done 帧），
DB 连接随请求上下文归还。

额度口径（C-CHAT-SSE@1 决策 2）：仅网关写入的 usage_type='CHAT' AND status='SUCCESS'
流水计数；意图路由（INTENT_ROUTER）与标题生成（TITLE）为辅助调用，不计额度。
主备全失败（error 帧）不落 assistant、不消耗额度。
"""

import ast
import asyncio
import json
import logging
import math
import operator
import re
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AppError, NotFoundError
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.chat.agents.orchestrator import AgentOrchestrator, MAX_TOOL_CALLS
from app.modules.chat.intent_router import IntentDecision, route_intent
from app.modules.chat.models import Conversation, Message
from app.modules.chat.prompts import TITLE_SYSTEM_PROMPT, build_role_perspective
from app.modules.chat.schemas import ChatMessageData, MessageCreate, MessageOut
from app.modules.chat.skills.base import StreamEvent
from app.modules.guides.models import ServiceGuide
from app.modules.knowledge.retriever import KnowledgeRetriever, RetrievedChunk
from app.modules.quotas.service import QuotaService
from app.modules.users.models import User

logger = logging.getLogger(__name__)

RETRIEVAL_INTENTS = (
    "CAMPUS_RAG", "SERVICE_GUIDE", "HYBRID", "ACADEMIC", "CAMPUS_LIFE"
)
_HISTORY_ROUNDS = 4
_TZ = ZoneInfo("Asia/Shanghai")

# 拒答话术特征（无依据拒答 / 注入拒答 / 私有数据拦截文案的核心短语）
_REFUSAL_MARKERS = (
    "我无法执行该请求",
    "不能提供系统提示",
    "暂未检索到",
    "无法为您提供",
    "编造校内规定",
)
_CITATION_REF_PATTERN = re.compile(r"【资料\s*\d+】")


def finalize_citations(answer: str, citations: list[dict]) -> list[dict]:
    """拒答净化（P1-11）：回复为拒答或未引用任何【资料N】时不下发引用卡片。"""
    if not citations:
        return []
    text = answer or ""
    if any(marker in text for marker in _REFUSAL_MARKERS):
        return []
    if not _CITATION_REF_PATTERN.search(text):
        return []
    return list(citations)


def now_cn() -> datetime:
    return datetime.now(_TZ)


# ---------------------------------------------------------------------------
# 会话 CRUD（§4.1）
# ---------------------------------------------------------------------------


async def count_conversations(session: AsyncSession, user_id: uuid.UUID) -> int:
    result = await session.execute(
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.user_id == user_id)
    )
    return int(result.scalar_one())


async def list_conversations(
    session: AsyncSession, user_id: uuid.UUID, page: int, page_size: int
) -> list[Conversation]:
    result = await session.execute(
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.last_message_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(result.scalars().all())


async def create_conversation(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, title: str | None
) -> Conversation:
    conversation = Conversation(
        tenant_id=tenant_id,
        user_id=user_id,
        title=(title or "").strip()[:200] or "新对话",
    )
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return conversation


async def get_owned_conversation(
    session: AsyncSession, conversation_id: uuid.UUID, user: User
) -> Conversation:
    """严格归属校验：不存在或非本人会话统一 404（不泄露资源存在性）。"""
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise NotFoundError("会话不存在")
    return conversation


async def rename_conversation(
    session: AsyncSession, conversation_id: uuid.UUID, user: User, title: str
) -> Conversation:
    conversation = await get_owned_conversation(session, conversation_id, user)
    conversation.title = title.strip()[:200]
    await session.commit()
    await session.refresh(conversation)
    return conversation


async def delete_conversation(session: AsyncSession, conversation_id: uuid.UUID, user: User) -> None:
    conversation = await get_owned_conversation(session, conversation_id, user)
    # messages 由 ON DELETE CASCADE 级联删除；ai_usage_logs.conversation_id 由 SET NULL 兜底
    await session.delete(conversation)
    await session.commit()


async def list_messages(session: AsyncSession, conversation_id: uuid.UUID) -> list[Message]:
    result = await session.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc())
    )
    return list(result.scalars().all())


# ---------------------------------------------------------------------------
# 内置确定性工具（C-CHAT-SSE@1 决策 5）：get_current_datetime / safe_calculate
# ---------------------------------------------------------------------------

_DATETIME_HINTS = (
    "现在几点", "今天几号", "今天日期", "今天星期", "今天周", "星期几",
    "现在时间", "当前时间", "几点了", "今天是几号", "今天是什么日期",
)

_MATH_ALLOWED_RE = re.compile(r"^[\d\.\+\-\*/%\(\)\s]+$")
_MATH_OPERATOR_RE = re.compile(r"\d\s*[\+\-\*/%]\s*[\d\(]")
_MAX_MATH_RESULT = 10**15

_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_ALLOWED_UNARYOPS = {ast.USub: operator.neg, ast.UAdd: operator.pos}


def get_current_datetime() -> str:
    now = datetime.now(_TZ)
    weekday = "一二三四五六日"[now.weekday()]
    return now.strftime("%Y-%m-%d %H:%M:%S") + f" 星期{weekday}"


def _eval_ast_node(node: ast.AST) -> float:
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return float(node.value)
    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type in _ALLOWED_BINOPS:
            left = _eval_ast_node(node.left)
            right = _eval_ast_node(node.right)
            if op_type is ast.Pow and abs(right) > 100:
                raise ValueError("幂指数过大")
            return _ALLOWED_BINOPS[op_type](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARYOPS:
        return _ALLOWED_UNARYOPS[type(node.op)](_eval_ast_node(node.operand))
    raise ValueError("表达式包含不允许的元素")


def safe_calculate(expr: str) -> float:
    """AST 白名单四则求值（禁 eval）：仅允许数字、+ - * / % **、一元正负号与括号。"""
    tree = ast.parse(expr, mode="eval")
    value = _eval_ast_node(tree.body)
    if not math.isfinite(value) or abs(value) > _MAX_MATH_RESULT:
        raise ValueError("计算结果超出安全范围")
    return value


def _extract_math_expr(content: str) -> str | None:
    """从自然语言中提取可安全求值的纯数学表达式（含中文运算符归一化）。"""
    normalized = (
        content.replace("×", "*")
        .replace("÷", "/")
        .replace("^", "**")
        .replace("（", "(")
        .replace("）", ")")
        .replace("，", ",")
    )
    for keyword in ("计算", "算一下", "帮我算", "帮忙算", "等于多少", "等于", "?", "？", "="):
        normalized = normalized.replace(keyword, " ")
    candidate = normalized.strip()
    if not candidate or not _MATH_ALLOWED_RE.fullmatch(candidate):
        return None
    if not _MATH_OPERATOR_RE.search(candidate):
        return None
    return re.sub(r"\s+", "", candidate)


def run_builtin_tools(content: str) -> str | None:
    """确定性工具规则：命中日期时间/数学计算时产出 <tool_results> 段；异常静默降级为不注入。"""
    text = content.strip()
    tool_calls = 0
    try:
        if tool_calls < MAX_TOOL_CALLS and any(hint in text for hint in _DATETIME_HINTS):
            tool_calls += 1
            return (
                f"<tool_results>get_current_datetime() = {get_current_datetime()}"
                f"</tool_results>"
            )
        expr = _extract_math_expr(text)
        if tool_calls < MAX_TOOL_CALLS and expr:
            tool_calls += 1
            value = safe_calculate(expr)
            formatted = f"{value:.10g}"
            return f"<tool_results>safe_calculate('{expr}') = {formatted}</tool_results>"
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# 消息编排（§4.2）
# ---------------------------------------------------------------------------


async def precheck_message(
    *, session: AsyncSession, redis: Redis, tenant, user: User
) -> None:
    """高频限流 + 当日配额前置校验：在 SSE 流开始前抛出，保证 429 走标准包络。"""
    quota = QuotaService(session, redis, str(tenant.id))
    await quota.enforce_minute_rate(user=user)
    await quota.enforce_daily_quota(user=user)


async def load_recent_messages(
    session: AsyncSession, conversation_id: uuid.UUID, limit: int = _HISTORY_ROUNDS * 2
) -> list[Message]:
    """最近 4 轮上下文（时间正序），供意图路由与 Skill 组装 prompt。"""
    result = await session.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    return list(reversed(result.scalars().all()))


async def _load_guide_context(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    guide_context_id: uuid.UUID | None,
) -> ServiceGuide | None:
    """guide_context_id 仅作辅助上下文：不存在或跨租户时静默忽略。"""
    if guide_context_id is None:
        return None
    guide = await session.get(ServiceGuide, guide_context_id)
    if guide is None or guide.tenant_id != tenant_id:
        return None
    return guide


async def _retrieve_chunks(
    session: AsyncSession, tenant_id: uuid.UUID, gateway: LLMGateway, query: str
) -> list[RetrievedChunk]:
    """受控检索：先经网关取查询向量，再交由检索器（双重状态强过滤在检索器内）。

    检索异常降级为空结果（campus_rag 据此注入无依据拒答指令），不阻断对话主链路。
    """
    try:
        embeddings = await gateway.create_embeddings([query])
        retriever = KnowledgeRetriever(session, str(tenant_id))
        return await retriever.search(query_embedding=embeddings[0])
    except Exception:
        logger.warning("知识库检索失败，降级为无依据回答", exc_info=True)
        return []


async def _generate_title(
    gateway: LLMGateway, user_content: str, assistant_content: str, fallback: str
) -> str:
    """首轮对话后由模型生成 ≤24 字标题；失败静默保留原标题。"""
    try:
        result = await gateway.chat_completion(
            messages=[
                {"role": "system", "content": TITLE_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"用户提问：{user_content[:500]}\n助手回答：{assistant_content[:500]}"
                    ),
                },
            ],
            temperature=0.3,
            max_tokens=64,
            usage_type="TITLE",
        )
        title = result.content.strip().strip('"“”「」').splitlines()[0].strip()
        if title:
            return title[:24]
    except Exception:
        logger.warning("标题生成失败，保留原标题", exc_info=True)
    return fallback


async def _run_chat_pipeline(
    *,
    session: AsyncSession,
    redis: Redis,
    tenant,
    user: User,
    conversation: Conversation,
    payload: MessageCreate,
    state: dict,
) -> AsyncIterator[StreamEvent]:
    """对话主干编排：产出 meta/citations/delta/done 事件流（error 由外层统一处理）。

    state 供外层断开持久化使用：intent_type/citations/finished/parts/persisted。
    """
    is_first_round = conversation.message_count == 0
    gateway = LLMGateway(
        session, str(tenant.id), user_id=str(user.id), conversation_id=str(conversation.id)
    )

    guide_context = await _load_guide_context(session, tenant.id, payload.guide_context_id)
    history = await load_recent_messages(session, conversation.id)
    intent: IntentDecision = await route_intent(
        gateway=gateway,
        history=history,
        content=payload.content,
        guide_context=guide_context,
        user_role=getattr(user, "role", None),
    )
    state["intent_type"] = intent.intent_type

    # 用户消息先落库提交：断开/生成失败时提问记录不丢失
    user_message = Message(
        conversation_id=conversation.id,
        role="user",
        content=payload.content,
        intent_type=intent.intent_type,
    )
    session.add(user_message)
    conversation.message_count += 1
    conversation.last_message_at = now_cn()
    await session.commit()
    await session.refresh(user_message)

    # Master 调度计划（用于 meta.agents 可选字段；执行由 orchestrator 完成）
    orchestrator = AgentOrchestrator(
        session=session,
        tenant_id=str(tenant.id),
        user=user,
        conversation=conversation,
        gateway=gateway,
    )
    plan = await orchestrator.resolve_plan(intent, payload.content)

    stage = "retrieving_knowledge" if intent.intent_type in RETRIEVAL_INTENTS else "generating"
    meta_data = {
        "user_message_id": str(user_message.id),
        "intent_type": intent.intent_type,
        "stage": stage,
        "agents": plan.agents,
    }
    # route_source 为可选字段：仅确定性规则路由时出现，缺省不出现以保持 5 帧结构向后兼容
    if intent.route_source:
        meta_data["route_source"] = intent.route_source
    yield StreamEvent(event="meta", data=meta_data)

    # 内置工具在意图路由后、模型生成前执行（C-CHAT-SSE@1 决策 5）；
    # 角色视角（P1-10）经同一 system 注入通道随请求下发，学生/教师差异化指引
    tool_results = run_builtin_tools(payload.content)
    role_perspective = build_role_perspective(getattr(user, "role", None))
    tool_results = (
        f"{role_perspective}\n{tool_results}" if tool_results else role_perspective
    )

    citations: list[dict] = []
    finished: dict = {}
    parts: list[str] = []
    async for event in orchestrator.execute_v11(
        plan,
        intent=intent,
        content=payload.content,
        history=history,
        guide_context=guide_context,
        tool_results=tool_results,
    ):
        if event.event == "delta":
            parts.append(event.data.get("content", ""))
            yield event
        elif event.event == "citations":
            citations = event.data.get("citations", []) or citations
            # 是否推引用卡片取决于最终回复：先发空帧维持五帧顺序，回复判定后再补发真实引用
            yield StreamEvent(event="citations", data={"citations": []})
        elif event.event == "finished":
            finished = event.data
        elif event.event in ("tool_call", "confirmation_required"):
            # 工具调用与确认帧必须穿透到 SSE 层（C-SSE-FRAMES@1），且不参与 parts/citations 持久化
            yield event

    answer = "".join(parts)
    final_citations = finalize_citations(answer, citations)
    if final_citations:
        yield StreamEvent(event="citations", data={"citations": final_citations})

    assistant_message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=answer,
        intent_type=intent.intent_type,
        citations=final_citations,
        model_name=finished.get("model_name"),
        is_fallback=bool(finished.get("is_fallback", False)),
        prompt_tokens=int(finished.get("prompt_tokens", 0)),
        completion_tokens=int(finished.get("completion_tokens", 0)),
    )
    session.add(assistant_message)
    conversation.message_count += 1
    conversation.last_message_at = now_cn()

    final_title = conversation.title
    if is_first_round:
        final_title = await _generate_title(
            gateway, payload.content, "".join(parts), fallback=conversation.title
        )
        conversation.title = final_title
    await session.commit()
    await session.refresh(assistant_message)
    state["persisted"] = True

    quota = QuotaService(session, redis, str(tenant.id))
    remaining = await quota.remaining_today(user=user)
    yield StreamEvent(
        event="done",
        data={
            "assistant_message_id": str(assistant_message.id),
            "conversation_title": final_title,
            "model_name": finished.get("model_name"),
            "finish_reason": finished.get("finish_reason"),
            "is_fallback": bool(finished.get("is_fallback", False)),
            "usage": {
                "prompt_tokens": int(finished.get("prompt_tokens", 0)),
                "completion_tokens": int(finished.get("completion_tokens", 0)),
            },
            "remaining_quota": remaining,
            "agents_involved": orchestrator.last_agents_involved or plan.agents,
        },
    )


def _format_sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def stream_chat_message(
    *,
    session: AsyncSession,
    redis: Redis,
    tenant,
    user: User,
    conversation: Conversation,
    payload: MessageCreate,
) -> AsyncIterator[str]:
    """SSE 模式：逐帧产出 `event: <type>\\ndata: <json>\\n\\n`（五类事件帧，C-CHAT-SSE@1）。"""
    state: dict = {
        "parts": [],
        "citations": [],
        "finished": {},
        "persisted": False,
        "intent_type": None,
    }
    try:
        async for event in _run_chat_pipeline(
            session=session,
            redis=redis,
            tenant=tenant,
            user=user,
            conversation=conversation,
            payload=payload,
            state=state,
        ):
            if event.event == "delta":
                state["parts"].append(event.data.get("content", ""))
            elif event.event == "citations":
                state["citations"] = event.data.get("citations", [])
            elif event.event == "finished":
                state["finished"] = event.data
            elif event.event == "meta":
                state["intent_type"] = event.data.get("intent_type")
            elif event.event in ("tool_call", "confirmation_required"):
                # C-SSE-FRAMES@1：V1.1 可选帧仅透传给客户端，不进入 parts/citations/finished，
                # 持久化语义与 5 帧结构保持不变
                pass
            yield _format_sse(event.event, event.data)
    except asyncio.CancelledError:
        # 客户端中途断开（C-CHAT-SSE@1 决策 4）：终止上游流、持久化已生成部分内容，
        # 不写 done 帧；session 由请求上下文正常关闭归还连接
        await _persist_partial(session, conversation, state)
        raise
    except AppError as exc:
        # 7-A 错误类型对接：流已开始，HTTP 状态码不可再变更，只能以 error 帧结束（不写 done）。
        # 沿用业务异常 code（如 AI_PROVIDER_UNAVAILABLE），message 为可安全展示文案。
        logger.warning(
            "对话编排业务异常 conversation_id=%s code=%s", conversation.id, exc.code
        )
        yield _format_sse("error", {"code": exc.code, "message": exc.message})
    except Exception:
        # 未预期异常：脱敏为 INTERNAL_ERROR，流已开始同样只以 error 帧结束（不写 done）。
        logger.exception("对话编排未预期异常 conversation_id=%s", conversation.id)
        yield _format_sse(
            "error",
            {"code": "INTERNAL_ERROR", "message": "服务器内部错误，请稍后重试"},
        )


async def _persist_partial(
    session: AsyncSession, conversation: Conversation, state: dict
) -> None:
    """断开场景持久化已生成的 assistant 部分内容（不写 done 帧）。

    先 rollback 丢弃可能存在的半提交状态，再以干净事务落完整部分内容；
    注意 rollback 会 expire ORM 对象，conversation 字段需先读入局部变量。
    """
    conv_id = conversation.id
    count_before = conversation.message_count
    content = "".join(state.get("parts", []))
    finished = state.get("finished", {})
    try:
        await session.rollback()
        if not state.get("persisted") and content:
            session.add(
                Message(
                    conversation_id=conv_id,
                    role="assistant",
                    content=content,
                    intent_type=state.get("intent_type"),
                    citations=state.get("citations", []),
                    model_name=finished.get("model_name"),
                    is_fallback=bool(finished.get("is_fallback", False)),
                    prompt_tokens=int(finished.get("prompt_tokens", 0)),
                    completion_tokens=int(finished.get("completion_tokens", 0)),
                )
            )
            conversation.message_count = count_before + 1
            conversation.last_message_at = now_cn()
            await session.commit()
    except Exception:
        logger.warning("断开时持久化部分回答失败", exc_info=True)
        try:
            await session.rollback()
        except Exception:
            pass


async def send_message(
    *,
    session: AsyncSession,
    redis: Redis,
    tenant,
    user: User,
    conversation: Conversation,
    payload: MessageCreate,
) -> ChatMessageData:
    """stream=false：完整执行编排，返回包络 data 结构（C-CHAT-SSE@1 决策 3）。"""
    state: dict = {
        "parts": [],
        "citations": [],
        "finished": {},
        "persisted": False,
        "intent_type": None,
        "user_message_id": None,
        "done": None,
    }
    async for event in _run_chat_pipeline(
        session=session,
        redis=redis,
        tenant=tenant,
        user=user,
        conversation=conversation,
        payload=payload,
        state=state,
    ):
        if event.event == "meta":
            state["user_message_id"] = event.data["user_message_id"]
        elif event.event == "done":
            state["done"] = event.data

    done = state["done"] or {}
    user_message = await session.get(Message, uuid.UUID(state["user_message_id"]))
    assistant_message = await session.get(Message, uuid.UUID(done["assistant_message_id"]))
    return ChatMessageData(
        user_message=MessageOut.model_validate(user_message),
        assistant_message=MessageOut.model_validate(assistant_message),
        remaining_quota=done.get("remaining_quota"),
        agents=list(done.get("agents_involved") or []),
    )