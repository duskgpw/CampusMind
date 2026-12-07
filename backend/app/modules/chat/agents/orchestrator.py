"""Master Agent 调度与执行轨迹（C-AGENT-REGISTRY@1 消费方）。

职责：
- 依据意图解析计划（单/顺序/并行），并行上限 MAX_PARALLEL_AGENTS；
- 逐 Agent 按其 knowledge_categories 做分类优先检索（无命中回退全库，避免误拒答）；
- 汇总/去重 citations、拼接 delta、折叠 finished；
- 单事务写一条 `agent_run_logs`（result_summary<=500 且不含正文，不阻断回答）；
- 有限自主常量：MAX_AGENT_ROUNDS / AGENT_TIMEOUT_SECONDS / TASK_TIMEOUT_SECONDS /
  MAX_TOOL_CALLS / MAX_PARALLEL_AGENTS。

失败语义（ARCHITECTURE.md §三）：单 Agent 失败降级（status=PARTIAL），全部失败抛
AiProviderUnavailableError（由 chat 层映射为 SSE error 帧，不写 done）。
"""

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, replace
from typing import AsyncIterator

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AiProviderUnavailableError
from app.core.config import settings
from app.core.database import SessionLocal
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.chat.agent_models import AgentRunLog
from app.modules.chat.agents.registry import AgentRegistryService
from app.modules.chat.intent_router import IntentDecision
from app.modules.chat.skills import get_skill_for_agent, get_skill_for_intent
from app.modules.chat.skills.base import BaseAgentSkill, SkillContext, StreamEvent
from app.modules.knowledge.models import KnowledgeCategory, KnowledgeChunk, KnowledgeDocument
from app.modules.knowledge.retriever import KnowledgeRetriever, RetrievedChunk

logger = logging.getLogger(__name__)

# 有限自主限制（ARCHITECTURE.md §六）
MAX_AGENT_ROUNDS = 3
AGENT_TIMEOUT_SECONDS = 20
TASK_TIMEOUT_SECONDS = 30
MAX_TOOL_CALLS = 3
MAX_PARALLEL_AGENTS = 2

_RETRIEVAL_INTENTS = ("CAMPUS_RAG", "SERVICE_GUIDE", "HYBRID", "ACADEMIC", "CAMPUS_LIFE")
_SUMMARY_MAX_CHARS = 500


@dataclass
class AgentPlan:
    agents: list[str]
    execution_mode: str  # SINGLE | SEQUENTIAL | PARALLEL
    items: list[tuple[str, BaseAgentSkill]]


class AgentOrchestrator:
    def __init__(
        self,
        *,
        session: AsyncSession,
        tenant_id: str,
        user,
        conversation,
        gateway,
    ) -> None:
        self._session = session
        self._tenant_id = str(tenant_id)
        self._user = user
        self._conversation = conversation
        self._gateway = gateway
        self._registry = AgentRegistryService(session, str(tenant_id))

        # execute() 运行后可读的结果（供 chat 层填 done.agents_involved 等）
        self.last_agents_involved: list[str] = []
        self.last_execution_mode: str = "SINGLE"
        self.last_status: str = "SUCCESS"
        self.last_log: AgentRunLog | None = None

    # ---------- 计划解析 ----------

    async def resolve_plan(self, intent: IntentDecision, content: str) -> AgentPlan:
        # 隐私意图确定性拦截：即使生产环境注册表非空，也必须固定走 OutOfScopePrivateSkill，
        # 不得降级到 GENERAL（否则绕过拦截、违规调用上游 LLM 并扣减用户额度，M04-R2-P1-01）。
        if intent.intent_type == "OUT_OF_SCOPE_PRIVATE":
            return AgentPlan(
                agents=["out_of_scope_private"],
                execution_mode="SINGLE",
                items=[("out_of_scope_private", get_skill_for_intent("OUT_OF_SCOPE_PRIVATE"))],
            )

        # 通用任务固定走 GENERAL Skill：上游 JSON 可能误带业务 agents（如 academic），
        # 若据此派给业务 Skill，会因知识库 0 切片触发强制拒答（Q20 硬伤）。
        if intent.intent_type == "GENERAL":
            return AgentPlan(
                agents=["general"],
                execution_mode="SINGLE",
                items=[("general", get_skill_for_intent("GENERAL"))],
            )

        enabled = await self._registry.list_enabled()
        enabled_keys = {agent.agent_key for agent in enabled}

        if intent.agents:
            candidate_keys = list(intent.agents)
        elif enabled:
            candidate_keys = [
                agent.agent_key for agent in await self._registry.resolve(intent.intent_type)
            ]
        else:
            candidate_keys = []

        items: list[tuple[str, BaseAgentSkill]] = []
        for key in candidate_keys:
            # 注册表非空时严格按启用列表过滤；为空时允许内置映射兜底（测试/dev 场景）
            if enabled and key not in enabled_keys:
                continue
            skill = get_skill_for_agent(key)
            if skill is not None:
                items.append((key, skill))

        if not items:
            if enabled:
                # 启用列表非空但候选 Agent 全被禁用过滤 → 明确降级 GENERAL，
                # 不得按原 intent_type 复活被禁用的专属 Skill（M04-P1-02）。
                items = [("general", get_skill_for_intent("GENERAL"))]
            else:
                # 注册表为空（测试/初始化场景）才允许按意图兜底，避免空计划。
                skill = get_skill_for_intent(intent.intent_type) or get_skill_for_intent("GENERAL")
                items = [(intent.intent_type.lower(), skill)]

        mode = intent.execution_mode
        if mode not in ("SINGLE", "SEQUENTIAL", "PARALLEL"):
            mode = "SINGLE" if len(items) <= 1 else "SEQUENTIAL"

        if mode == "SINGLE" and len(items) > 1:
            items = items[:1]
        elif mode == "PARALLEL":
            items = items[:MAX_PARALLEL_AGENTS]
        else:
            items = items[:MAX_AGENT_ROUNDS]

        return AgentPlan(
            agents=[key for key, _ in items],
            execution_mode=mode,
            items=items,
        )

    # ---------- 执行 ----------

    async def execute(
        self,
        plan: AgentPlan,
        *,
        intent: IntentDecision,
        content: str,
        history: list,
        guide_context,
        tool_results: str | None,
    ) -> AsyncIterator[StreamEvent]:
        # 整任务超时（M04-P2-01）：顺序多 Agent 累加耗时不得突破 TASK_TIMEOUT_SECONDS，
        # 超限即中止并按失败语义抛 AiProviderUnavailableError（下游仅发 error 帧）。
        try:
            async with asyncio.timeout(TASK_TIMEOUT_SECONDS):
                async for event in self._execute_impl(
                    plan,
                    intent=intent,
                    content=content,
                    history=history,
                    guide_context=guide_context,
                    tool_results=tool_results,
                ):
                    yield event
        except TimeoutError as exc:
            self.last_agents_involved = []
            self.last_execution_mode = plan.execution_mode
            self.last_status = "FAILED"
            await self._write_log(
                plan=plan,
                intent=intent,
                status="FAILED",
                error_code="TASK_TIMEOUT",
                duration_ms=int(TASK_TIMEOUT_SECONDS * 1000),
                involved=[],
                answer_chars=0,
            )
            raise AiProviderUnavailableError("AI 服务繁忙，请稍后再试") from exc

    async def _execute_impl(
        self,
        plan: AgentPlan,
        *,
        intent: IntentDecision,
        content: str,
        history: list,
        guide_context,
        tool_results: str | None,
    ) -> AsyncIterator[StreamEvent]:
        start = time.perf_counter()
        parts: list[str] = []
        citations_map: dict[str, dict] = {}
        finished: dict = {}
        involved: list[str] = []
        status = "SUCCESS"
        error_code: str | None = None

        base_ctx = SkillContext(
            session=self._session,
            tenant_id=self._tenant_id,
            user=self._user,
            conversation=self._conversation,
            content=content,
            intent=intent,
            history=history,
            retrieved_chunks=[],
            guide_context=guide_context,
            tool_results=tool_results,
            gateway=self._gateway,
        )

        if plan.execution_mode == "PARALLEL" and len(plan.items) > 1:
            async def _run_item(key: str, skill: BaseAgentSkill):
                # 并行分支为每个 Agent 使用独立 session/gateway：AsyncSession 非并发安全，
                # 隔离后既能真正 asyncio.gather 并行、又不触发共享会话并发 flush 冲突。
                async with SessionLocal() as item_session:
                    item_gateway = LLMGateway(
                        item_session,
                        self._tenant_id,
                        user_id=str(self._user.id),
                        conversation_id=str(self._conversation.id),
                    )
                    chunks = await self._retrieve(
                        intent, content, skill, session=item_session, gateway=item_gateway
                    )
                    ctx = SkillContext(
                        session=item_session,
                        tenant_id=self._tenant_id,
                        user=self._user,
                        conversation=self._conversation,
                        content=content,
                        intent=intent,
                        history=history,
                        retrieved_chunks=chunks,
                        guide_context=guide_context,
                        tool_results=tool_results,
                        gateway=item_gateway,
                    )
                    events: list[StreamEvent] = []
                    async with asyncio.timeout(AGENT_TIMEOUT_SECONDS):
                        async for event in skill.handle(ctx):
                            events.append(event)
                    await item_session.commit()
                    return key, events

            results = await asyncio.gather(
                *[_run_item(key, skill) for key, skill in plan.items],
                return_exceptions=True,
            )
            ok = 0
            merged_events: list[StreamEvent] = []
            for (key, _skill), result in zip(plan.items, results):
                if isinstance(result, Exception):
                    status = "PARTIAL"
                    error_code = self._err_code(result)
                    logger.warning("并行 Agent %s 执行失败：%s", key, result)
                    continue
                ok += 1
                involved.append(key)
                _, events = result
                merged_events.extend(events)
            for event in merged_events:
                if event.event == "citations":
                    self._merge_citations(citations_map, event.data.get("citations", []))
                elif event.event == "delta":
                    parts.append(event.data.get("content", ""))
                elif event.event == "finished":
                    finished = event.data
            if citations_map:
                yield StreamEvent("citations", {"citations": list(citations_map.values())})
            for piece in parts:
                if piece:
                    yield StreamEvent("delta", {"content": piece})
            if ok == 0:
                status = "FAILED"
        else:
            for key, skill in plan.items:
                chunks = await self._retrieve(
                    intent, content, skill, session=self._session, gateway=self._gateway
                )
                ctx = replace(base_ctx, retrieved_chunks=chunks)
                try:
                    async with asyncio.timeout(AGENT_TIMEOUT_SECONDS):
                        async for event in skill.handle(ctx):
                            if event.event == "delta":
                                parts.append(event.data.get("content", ""))
                                yield event
                            elif event.event == "citations":
                                self._merge_citations(
                                    citations_map, event.data.get("citations", [])
                                )
                                yield StreamEvent(
                                    "citations", {"citations": list(citations_map.values())}
                                )
                            elif event.event == "finished":
                                finished = event.data
                    involved.append(key)
                except TimeoutError:
                    error_code = "AGENT_TIMEOUT"
                    status = "FAILED" if len(plan.items) == 1 and not involved else "PARTIAL"
                    logger.warning("Agent %s 执行超时（>%ss）", key, AGENT_TIMEOUT_SECONDS)
                except Exception as exc:  # noqa: BLE001 - 降级到其余 Agent
                    error_code = self._err_code(exc)
                    status = "FAILED" if len(plan.items) == 1 and not involved else "PARTIAL"
                    logger.warning("Agent %s 执行异常：%s", key, exc)

            # 顺序/单 Agent 模式：所有 Agent 均失败（无任一成功）即整任务失败，
            # 与并行分支 ok==0 对齐，触发下游 AiProviderUnavailableError（M04-P1-03）。
            if not involved:
                status = "FAILED"

        yield StreamEvent("finished", self._finished_payload(finished))

        duration_ms = int((time.perf_counter() - start) * 1000)
        self.last_agents_involved = involved or plan.agents
        self.last_execution_mode = plan.execution_mode
        self.last_status = status
        await self._write_log(
            plan=plan,
            intent=intent,
            status=status,
            error_code=error_code,
            duration_ms=duration_ms,
            involved=involved,
            answer_chars=len("".join(parts)),
        )

        if status == "FAILED":
            raise AiProviderUnavailableError("AI 服务繁忙，请稍后再试")

    # ---------- 检索（分类优先，无命中回退全库） ----------

    async def _retrieve(
        self, intent: IntentDecision, content: str, skill: BaseAgentSkill, *, session, gateway
    ) -> list[RetrievedChunk]:
        if intent.intent_type not in _RETRIEVAL_INTENTS:
            return []
        categories = getattr(skill, "knowledge_categories", None)
        try:
            query = intent.rewritten_query or content
            embeddings = await gateway.create_embeddings([query])
            embedding = embeddings[0]
            if categories:
                chunks = await self._search_categories(embedding, categories, session)
                if chunks:
                    return chunks
            retriever = KnowledgeRetriever(session, self._tenant_id)
            return await retriever.search(query_embedding=embedding)
        except Exception:
            logger.warning("Agent 知识检索失败，降级为无依据回答", exc_info=True)
            return []

    async def _search_categories(
        self, embedding: list[float], categories: tuple[str, ...], session
    ) -> list[RetrievedChunk]:
        distance = KnowledgeChunk.embedding.cosine_distance(embedding)
        stmt = (
            select(
                KnowledgeChunk.id,
                KnowledgeChunk.document_id,
                KnowledgeChunk.content,
                KnowledgeChunk.chunk_index,
                (1 - distance).label("similarity"),
                KnowledgeDocument.title,
                KnowledgeDocument.source_url,
                KnowledgeDocument.publisher,
                KnowledgeDocument.published_at,
            )
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .join(KnowledgeCategory, KnowledgeCategory.id == KnowledgeDocument.category_id)
            .where(
                KnowledgeChunk.tenant_id == self._tenant_id,
                KnowledgeDocument.processing_status == "READY",
                KnowledgeDocument.effective_status == "ACTIVE",
                KnowledgeCategory.code.in_(categories),
                or_(
                    KnowledgeDocument.expires_at.is_(None),
                    KnowledgeDocument.expires_at > func.now(),
                ),
            )
            .order_by(distance)
            .limit(settings.RETRIEVAL_TOP_K)
        )
        rows = (await session.execute(stmt)).all()
        results: list[RetrievedChunk] = []
        for row in rows:
            similarity = float(row.similarity)
            if similarity < settings.RETRIEVAL_MIN_SCORE:
                break
            results.append(
                RetrievedChunk(
                    chunk_id=str(row.id),
                    document_id=str(row.document_id),
                    content=row.content,
                    chunk_index=row.chunk_index,
                    similarity=similarity,
                    title=row.title,
                    source_url=row.source_url,
                    publisher=row.publisher,
                    published_at=row.published_at,
                )
            )
        return results

    # ---------- 执行日志 ----------

    async def _write_log(
        self,
        *,
        plan: AgentPlan,
        intent: IntentDecision,
        status: str,
        error_code: str | None,
        duration_ms: int,
        involved: list[str],
        answer_chars: int,
    ) -> None:
        summary = (
            f"route={intent.intent_type}; mode={plan.execution_mode}; "
            f"agents={','.join(involved or plan.agents)}; status={status}; "
            f"answer_chars={answer_chars}"
        )[:_SUMMARY_MAX_CHARS]
        try:
            # 独立短事务落库：FAILED/TASK_TIMEOUT 日志需在主链路抛异常回滚后仍可见（M04-R2-P2-01）。
            async with SessionLocal() as log_session:
                log = AgentRunLog(
                    tenant_id=uuid.UUID(self._tenant_id),
                    task_id=uuid.uuid4(),
                    conversation_id=self._conversation.id,
                    message_id=None,
                    user_id=self._user.id,
                    route_decision=intent.intent_type,
                    agents_involved=list(involved or plan.agents),
                    execution_mode=plan.execution_mode,
                    duration_ms=duration_ms,
                    status=status,
                    result_summary=summary,
                    error_code=error_code,
                )
                log_session.add(log)
                await log_session.commit()
            self.last_log = log
        except Exception:
            logger.warning("写入 agent_run_logs 失败（不阻断回答）", exc_info=True)

    # ---------- 辅助 ----------

    @staticmethod
    def _merge_citations(target: dict[str, dict], citations: list[dict]) -> None:
        for item in citations or []:
            doc_id = str(item.get("document_id"))
            if doc_id not in target:
                target[doc_id] = item

    @staticmethod
    def _finished_payload(finished: dict) -> dict:
        return {
            "model_name": (finished or {}).get("model_name"),
            "is_fallback": bool((finished or {}).get("is_fallback", False)),
            "prompt_tokens": int((finished or {}).get("prompt_tokens", 0)),
            "completion_tokens": int((finished or {}).get("completion_tokens", 0)),
        }

    @staticmethod
    def _err_code(exc: Exception) -> str:
        code = getattr(exc, "code", None)
        return code if isinstance(code, str) and code else "AGENT_ERROR"