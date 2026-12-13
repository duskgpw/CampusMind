"""公共只读工具（C-TOOL-DEF@1 消费方）。

8 个 READ 工具：`kb_search`/`doc_search`/`datetime`/`calculate`/`info_digest`/
`notices`/`faqs`/`service_guides`。全部 `kind="read"`、`requires_confirmation=False`、
`action_type=None`，handler 只读不写库（`notices`/`faqs`/`service_guides` 复用服务层只读
方法，不做 `commit`；`kb_search`/`doc_search` 复用 `KnowledgeRetriever`，
`Embedding` 记账由 `LLMGateway` 自行 `flush`）。

身份强绑定（REQ-TR-01）：handler 统一签名 `async def handler(ctx, args, session) -> dict`，
`user_id`/`tenant_id`/`role` 只从运行时 `ctx` 读取；`args` 中即使出现同名身份字段也
**一律忽略**，租户过滤永远由 ctx 决定（公开库仅按 tenant 过滤，不含 owner 条件）。
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.chat.tools.registry import ToolDefinition, ToolRegistry
from app.modules.guides.service import FaqService, GuideService
from app.modules.knowledge.retriever import KnowledgeRetriever
from app.modules.notices.service import NoticeService

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
# 公开读工具对全部内置角色开放（角色白名单仍由 ToolRuntime 按 Agent 再收窄）
PUBLIC_TOOL_ROLES = ("STUDENT", "TEACHER", "ADMIN")

_SNIPPET_MAX_CHARS = 500
_DEFAULT_LIMIT = 5
_MAX_LIMIT = 20
_DEFAULT_TOP_K = 5
_MAX_TOP_K = 10
_DEFAULT_DIGEST_POINTS = 5
_MAX_DIGEST_POINTS = 10
_DIGEST_POINT_MAX_CHARS = 160

# 句子切分（中英文句末标点 + 换行）；零宽 lookbehind 在中文无空格场景下不可靠，
# 因此用「非句末字符 + 可选句末字符」的贪婪匹配收集语句。
# 英文句点仅在后接空白或文本结尾时算句末，避免把 3.14 拆成两句
_SENTENCE_END_DOT_RE = re.compile(r"[.](?=\s|$)")
_SENTENCE_RE = re.compile(r"[^。！？；!?\n]+[。！？；!?]?")


@dataclass(frozen=True, slots=True)
class _Identity:
    user_id: str
    tenant_id: uuid.UUID
    role: str


# ---------------------------------------------------------------------------
# 运行时身份与参数读取
# ---------------------------------------------------------------------------


def _read_field(source: Any, name: str) -> Any:
    if source is None:
        return None
    if isinstance(source, Mapping):
        return source.get(name)
    return getattr(source, name, None)


def _to_uuid(value: Any) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"无效的租户标识：{value!r}") from exc


def _identity(ctx: Any) -> _Identity:
    """从运行时 ctx 提取身份；仅接受 `ctx.user` 或 ctx 自身字段，绝不读 args。"""
    user = _read_field(ctx, "user")
    user_id = _read_field(user, "id") or _read_field(ctx, "user_id")
    tenant_id = _read_field(user, "tenant_id") or _read_field(ctx, "tenant_id")
    role = _read_field(user, "role") or _read_field(ctx, "role")
    if user_id is None or tenant_id is None:
        raise ValueError(
            "工具执行缺少运行时身份：user_id/tenant_id 必须由 ToolRuntime 注入，不得来自模型参数"
        )
    return _Identity(
        user_id=str(user_id),
        tenant_id=_to_uuid(tenant_id),
        role=str(role or "").strip().upper(),
    )


def _args(args: Any) -> dict[str, Any]:
    return dict(args) if isinstance(args, Mapping) else {}


def _required_text(args: Any, field: str) -> str:
    value = str(_args(args).get(field) or "").strip()
    if not value:
        raise ValueError(f"{field} 不能为空")
    return value


def _optional_text(args: Any, field: str) -> str | None:
    value = str(_args(args).get(field) or "").strip()
    return value or None


def _bounded_int(args: Any, field: str, *, default: int, maximum: int) -> int:
    raw = _args(args).get(field)
    try:
        value = int(raw) if raw is not None else default
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, maximum))


def _snippet(text: str | None) -> str:
    return (text or "")[:_SNIPPET_MAX_CHARS]


# ---------------------------------------------------------------------------
# handler：kb_search / doc_search（复用既有公开知识检索）
# ---------------------------------------------------------------------------


async def _search_public_chunks(
    *,
    session: Any,
    identity: _Identity,
    query: str,
    top_k: int,
    document_id: str | None = None,
):
    gateway = LLMGateway(
        session,
        str(identity.tenant_id),
        user_id=identity.user_id,
    )
    embeddings = await gateway.create_embeddings([query])
    if not embeddings:
        raise ValueError("Embedding 服务返回空向量")
    # document_id 在 SQL WHERE 下推，避免先取全库 top_k 再在 Python 侧过滤（会漏掉目标文档切片）
    return await KnowledgeRetriever(session, str(identity.tenant_id)).search(
        query_embedding=embeddings[0],
        top_k=top_k,
        document_id=document_id,
    )


def _chunk_payload(chunk) -> dict[str, Any]:
    return {
        "chunk_id": str(chunk.chunk_id),
        "document_id": str(chunk.document_id),
        "title": chunk.title,
        "content": _snippet(chunk.content),
        "similarity": round(float(chunk.similarity), 4),
        "source_url": chunk.source_url,
        "publisher": chunk.publisher,
        "page_ref": {"chunk_index": chunk.chunk_index},
    }


async def kb_search(ctx: Any, args: Any, session: Any) -> dict[str, Any]:
    """公开知识库检索：仅按运行时 tenant_id 过滤（公开库无 owner 条件）。"""
    identity = _identity(ctx)
    query = _required_text(args, "query")
    top_k = _bounded_int(args, "top_k", default=_DEFAULT_TOP_K, maximum=_MAX_TOP_K)
    chunks = await _search_public_chunks(
        session=session, identity=identity, query=query, top_k=top_k
    )
    return {"items": [_chunk_payload(chunk) for chunk in chunks], "total": len(chunks)}


async def doc_search(ctx: Any, args: Any, session: Any) -> dict[str, Any]:
    """指定文档内检索原文段落；身份证同 kb_search，额外按 document_id 过滤。"""
    identity = _identity(ctx)
    query = _required_text(args, "query")
    top_k = _bounded_int(args, "top_k", default=_DEFAULT_TOP_K, maximum=_MAX_TOP_K)
    document_id = _optional_text(args, "document_id")
    chunks = await _search_public_chunks(
        session=session,
        identity=identity,
        query=query,
        top_k=top_k,
        document_id=document_id,
    )
    return {"items": [_chunk_payload(chunk) for chunk in chunks], "total": len(chunks)}


# ---------------------------------------------------------------------------
# handler：datetime / calculate
# ---------------------------------------------------------------------------


async def datetime_now(ctx: Any, args: Any, session: Any) -> dict[str, Any]:
    """当前时间（固定 Asia/Shanghai），供学期节点与时效性判断使用。"""
    _identity(ctx)
    now = datetime.now(SHANGHAI_TZ)
    return {
        "value": {
            "datetime": now.isoformat(timespec="seconds"),
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S"),
            "weekday": "一二三四五六日"[now.weekday()],
            "timezone": "Asia/Shanghai",
        }
    }


async def calculate(ctx: Any, args: Any, session: Any) -> dict[str, Any]:
    """受限算术求值：复用 chat.service.safe_calculate（AST 白名单，禁 eval）。"""
    _identity(ctx)
    expression = _required_text(args, "expression")
    # 延迟导入：chat.service 依赖较重，避免 tools 包在模块导入期拉起整条对话链路
    from app.modules.chat.service import safe_calculate

    value = safe_calculate(expression)
    return {"value": {"expression": expression, "result": float(f"{value:.10g}")}}


# ---------------------------------------------------------------------------
# handler：info_digest（确定性抽取式要点）
# ---------------------------------------------------------------------------


def _digest_points(text: str, max_points: int) -> tuple[list[str], bool]:
    normalized = _SENTENCE_END_DOT_RE.sub("。", " ".join(text.split()))
    sentences = [
        " ".join(match.group(0).split())
        for match in _SENTENCE_RE.finditer(normalized)
        if match.group(0).strip()
    ]
    unique: list[str] = []
    seen: set[str] = set()
    for sentence in sentences:
        if sentence in seen:
            continue
        seen.add(sentence)
        unique.append(sentence[:_DIGEST_POINT_MAX_CHARS])
    return unique[:max_points], len(unique) > max_points


async def info_digest(ctx: Any, args: Any, session: Any) -> dict[str, Any]:
    """把长材料归纳为要点；确定性句子级抽取，不调用 LLM、不落库。"""
    _identity(ctx)
    text = _required_text(args, "text")
    max_points = _bounded_int(
        args, "max_points", default=_DEFAULT_DIGEST_POINTS, maximum=_MAX_DIGEST_POINTS
    )
    points, truncated = _digest_points(text, max_points)
    return {
        "items": [
            {"index": index, "point": point}
            for index, point in enumerate(points, start=1)
        ],
        "total": len(points),
        "truncated": truncated,
        "source_chars": len(text),
    }


# ---------------------------------------------------------------------------
# handler：notices / faqs（复用服务层只读方法，不 commit）
# ---------------------------------------------------------------------------


async def notices(ctx: Any, args: Any, session: Any) -> dict[str, Any]:
    """本租户已发布且未过期的通知（标题/分类/摘要）。"""
    identity = _identity(ctx)
    keyword = _optional_text(args, "keyword")
    limit = _bounded_int(args, "limit", default=_DEFAULT_LIMIT, maximum=_MAX_LIMIT)
    items = await NoticeService(session, identity.tenant_id).list_published_for_ai(
        identity.tenant_id,
        keyword=keyword,
        limit=limit,
    )
    return {"items": items, "total": len(items)}


async def faqs(ctx: Any, args: Any, session: Any) -> dict[str, Any]:
    """本租户已发布 FAQ（问题/分类/答案摘要）。"""
    identity = _identity(ctx)
    keyword = _optional_text(args, "keyword")
    limit = _bounded_int(args, "limit", default=_DEFAULT_LIMIT, maximum=_MAX_LIMIT)
    items = await FaqService(session, identity.tenant_id).list_for_ai(
        identity.tenant_id,
        keyword=keyword,
        limit=limit,
    )
    return {"items": items, "total": len(items)}


async def service_guides(ctx: Any, args: Any, session: Any) -> dict[str, Any]:
    """本租户已发布办事指南（标题/分类/办理摘要）。"""
    identity = _identity(ctx)
    keyword = _optional_text(args, "keyword")
    limit = _bounded_int(args, "limit", default=_DEFAULT_LIMIT, maximum=_MAX_LIMIT)
    items = await GuideService(session, identity.tenant_id).list_for_ai(
        identity.tenant_id,
        keyword=keyword,
        limit=limit,
    )
    return {"items": items, "total": len(items)}


# ---------------------------------------------------------------------------
# 工具定义与注册
# ---------------------------------------------------------------------------

PUBLIC_TOOL_NAMES: tuple[str, ...] = (
    "kb_search",
    "doc_search",
    "datetime",
    "calculate",
    "info_digest",
    "notices",
    "faqs",
    "service_guides",
)

_SEARCH_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "检索词或自然语言问题"},
        "top_k": {
            "type": "integer",
            "description": f"返回条数（1~{_MAX_TOP_K}，默认 {_DEFAULT_TOP_K}）",
        },
    },
    "required": ["query"],
    "additionalProperties": False,
}

_TOOL_COPY_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "keyword": {"type": "string", "description": "可选关键词，按标题/正文模糊匹配"},
        "limit": {
            "type": "integer",
            "description": f"返回条数上限（1~{_MAX_LIMIT}，默认 {_DEFAULT_LIMIT}）",
        },
    },
    "required": [],
    "additionalProperties": False,
}

_PUBLIC_TOOL_DEFINITIONS: tuple[ToolDefinition, ...] = (
    ToolDefinition(
        name="kb_search",
        description="检索校园公开知识库，返回与查询最相关的官方资料片段（按当前租户隔离）。",
        parameters=_SEARCH_PARAMS,
        kind="read",
        allowed_roles=PUBLIC_TOOL_ROLES,
        requires_confirmation=False,
        action_type=None,
        parallel_safe=True,
        handler_ref=f"{__name__}.kb_search",
    ),
    ToolDefinition(
        name="doc_search",
        description="在指定文档范围内检索原文段落；不传 document_id 时等价于全库检索。",
        parameters={
            **_SEARCH_PARAMS,
            "properties": {
                **_SEARCH_PARAMS["properties"],
                "document_id": {"type": "string", "description": "限定检索的文档 ID"},
            },
        },
        kind="read",
        allowed_roles=PUBLIC_TOOL_ROLES,
        requires_confirmation=False,
        action_type=None,
        parallel_safe=True,
        handler_ref=f"{__name__}.doc_search",
    ),
    ToolDefinition(
        name="datetime",
        description="获取当前日期与时间（Asia/Shanghai），用于学期节点、作息与时效性判断。",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        kind="read",
        allowed_roles=PUBLIC_TOOL_ROLES,
        requires_confirmation=False,
        action_type=None,
        parallel_safe=True,
        handler_ref=f"{__name__}.datetime_now",
    ),
    ToolDefinition(
        name="calculate",
        description="计算数学表达式；仅支持数字、+ - * / // % **、一元正负号与括号。",
        parameters={
            "type": "object",
            "properties": {
                "expression": {"type": "string", "description": "待求值的数学表达式"}
            },
            "required": ["expression"],
            "additionalProperties": False,
        },
        kind="read",
        allowed_roles=PUBLIC_TOOL_ROLES,
        requires_confirmation=False,
        action_type=None,
        parallel_safe=True,
        handler_ref=f"{__name__}.calculate",
    ),
    ToolDefinition(
        name="info_digest",
        description="把长材料归纳为要点摘要（句子级抽取，最多 max_points 条）。",
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "待归纳的文本"},
                "max_points": {
                    "type": "integer",
                    "description": f"要点条数（1~{_MAX_DIGEST_POINTS}，默认 {_DEFAULT_DIGEST_POINTS}）",
                },
            },
            "required": ["text"],
            "additionalProperties": False,
        },
        kind="read",
        allowed_roles=PUBLIC_TOOL_ROLES,
        requires_confirmation=False,
        action_type=None,
        parallel_safe=True,
        handler_ref=f"{__name__}.info_digest",
    ),
    ToolDefinition(
        name="notices",
        description="查询本租户已发布且未过期的通知公告摘要（可按关键词过滤）。",
        parameters=_TOOL_COPY_PARAMS,
        kind="read",
        allowed_roles=PUBLIC_TOOL_ROLES,
        requires_confirmation=False,
        action_type=None,
        parallel_safe=True,
        handler_ref=f"{__name__}.notices",
    ),
    ToolDefinition(
        name="faqs",
        description="查询本租户已发布的常见问题（FAQ）问答摘要（可按关键词过滤）。",
        parameters=_TOOL_COPY_PARAMS,
        kind="read",
        allowed_roles=PUBLIC_TOOL_ROLES,
        requires_confirmation=False,
        action_type=None,
        parallel_safe=True,
        handler_ref=f"{__name__}.faqs",
    ),
    ToolDefinition(
        name="service_guides",
        description="查询本租户已发布的办事指南（标题、办理部门与流程摘要，可按关键词过滤）。",
        parameters=_TOOL_COPY_PARAMS,
        kind="read",
        allowed_roles=PUBLIC_TOOL_ROLES,
        requires_confirmation=False,
        action_type=None,
        parallel_safe=True,
        handler_ref=f"{__name__}.service_guides",
    ),
)


def register_public_tools(registry: ToolRegistry) -> None:
    """把 7 个公共 READ 工具注册进注册表（同名覆盖，可重复调用）。"""
    for definition in _PUBLIC_TOOL_DEFINITIONS:
        registry.register(definition)