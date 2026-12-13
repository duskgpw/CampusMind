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
import json
import logging
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import AsyncIterator
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AiProviderUnavailableError
from app.core.config import settings
from app.core.database import SessionLocal
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.chat.agent_models import AgentRunLog
from app.modules.chat.agents.registry import AgentRegistryService, resolve_skill
from app.modules.chat.intent_router import IntentDecision
from app.modules.chat.models import Message
from app.modules.chat.prompts import (
    SYSTEM_RULES_BLOCK,
    wrap_history_messages,
    wrap_untrusted_docs,
    wrap_untrusted_text,
)
from app.modules.chat.skills import get_skill_for_agent, get_skill_for_intent
from app.modules.chat.skills.base import BaseAgentSkill, SkillContext, StreamEvent, build_citations
from app.modules.chat.tools.registry import DEFAULT_AGENT_TOOLS
from app.modules.guides.models import ServiceGuide
from app.modules.guides.service import GuideService
from app.modules.knowledge.models import KnowledgeCategory, KnowledgeChunk, KnowledgeDocument
from app.modules.knowledge.retriever import KnowledgeRetriever, RetrievedChunk
from app.modules.personal.memory_service import build_authorized_context
from app.modules.personal.retriever import (
    PERSONAL_MIN_SCORE,
    PERSONAL_TOP_K,
    PUBLIC_TOP_K,
    UNIFIED_MAX_RESULTS,
    PersonalRetriever,
    UnifiedChunk,
)

logger = logging.getLogger(__name__)

# 有限自主限制（ARCHITECTURE.md §六）
MAX_AGENT_ROUNDS = 3
AGENT_TIMEOUT_SECONDS = 20
TASK_TIMEOUT_SECONDS = 30
MAX_TOOL_CALLS = 3
MAX_PARALLEL_AGENTS = 2

_RETRIEVAL_INTENTS = ("CAMPUS_RAG", "SERVICE_GUIDE", "HYBRID", "ACADEMIC", "CAMPUS_LIFE")
_SUMMARY_MAX_CHARS = 500

# C-RETRIEVAL-GATE@1：分类命中需足够强才短路，否则与全库结果合并
_RETRIEVAL_STRONG_DEFAULT = 0.58
# C-GUIDE-EVIDENCE@1：办事指南业务表回退
_GUIDE_AI_LIMIT = 10
_GUIDE_TOP_N = 3
_GUIDE_SIMILARITY = 0.50
# C-MASTER-MERGE@1：单次推理预算（阶段7审批裁决：优先保障多 Agent 完整不截断，Master <=800 / 子 <=350）
_MASTER_MAX_TOKENS = 800
_SUBAGENT_MAX_TOKENS = 320

# P1-04：多 Agent 合并后的文档配额（单 Agent 仍沿用 settings.RETRIEVAL_TOP_K=6）
_MULTI_AGENT_MERGE_TOP_K = 12
# P1-04：个人库检索适用的 Skill（个人域意图下即使非公共检索意图也需联查个人库）
_PERSONAL_RETRIEVAL_SKILLS = frozenset({"knowledge_agent", "personal_assistant"})

# C-ORCH-CONTEXT@1：settings.V11_TASK_TIMEOUT_SECONDS 缺省时的回退值（仅 V1.1 入口使用）
_V11_TASK_TIMEOUT_FALLBACK = 45
# 只读工具：仅此类工具允许以独立 session 并行执行（无写副作用）
_READ_TOOL_NAMES = frozenset({"kb_search", "doc_search", "datetime"})
_TOOL_SNIPPET_MAX_CHARS = 200
_TOOL_TIMEZONE = ZoneInfo("Asia/Shanghai")

# V1.1 六 Agent 键（C-AGENT-SIX@1）：这些键由 resolve_skill 解析（DB 优先、内置回落）
_V11_AGENT_KEYS = frozenset(DEFAULT_AGENT_TOOLS)
# V1.0 旧内置键：保持冻结的内置 Skill 语义，DB 行为参数仅对 V1.1 六 Agent 与自定义 Agent 生效
_LEGACY_AGENT_KEYS = frozenset({"campus_qa", "academic", "campus_life", "service"})
# Skill 产生、由编排层原样透传给 SSE 层的事件（C-SSE-FRAMES@1）
_PASSTHROUGH_EVENTS = frozenset({"tool_call", "confirmation_required"})


@dataclass
class AgentPlan:
    agents: list[str]
    execution_mode: str  # SINGLE | SEQUENTIAL | PARALLEL
    items: list[tuple[str, BaseAgentSkill]]


@dataclass
class _SubagentResult:
    answer: str
    chunks: list[RetrievedChunk]
    finished: dict
    # 子 Agent 产生的 tool_call / confirmation_required 事件，由编排层原样透传
    events: list[StreamEvent] = field(default_factory=list)


@dataclass
class _MergeOutcome:
    content: str
    citations: list[dict]
    finished: dict
    involved: list[str]
    status: str
    error_code: str | None
    events: list[StreamEvent] = field(default_factory=list)


class _SubagentGateway:
    """子 Agent 网关包装：固定 usage_type=CHAT_SUBAGENT（不扣用户次数）并限制单次生成长度。"""

    def __init__(self, gateway) -> None:
        self._gateway = gateway

    def __getattr__(self, name):
        return getattr(self._gateway, name)

    def chat_completion_stream(
        self,
        *,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
        model_type: str = "CHAT",
        usage_type: str | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ):
        capped = _SUBAGENT_MAX_TOKENS if max_tokens is None else min(int(max_tokens), _SUBAGENT_MAX_TOKENS)
        return self._gateway.chat_completion_stream(
            messages=messages,
            temperature=temperature,
            max_tokens=capped,
            model_type=model_type,
            usage_type="CHAT_SUBAGENT",
            tools=tools,
            tool_choice=tool_choice,
        )

    async def chat_completion(
        self,
        *,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
        model_type: str = "CHAT",
        usage_type: str | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ):
        # 与 stream 包装对齐：透传 tools/tool_choice，并固定 CHAT_SUBAGENT（不扣用户次数）
        capped = _SUBAGENT_MAX_TOKENS if max_tokens is None else min(int(max_tokens), _SUBAGENT_MAX_TOKENS)
        return await self._gateway.chat_completion(
            messages=messages,
            temperature=temperature,
            max_tokens=capped,
            model_type=model_type,
            usage_type="CHAT_SUBAGENT",
            tools=tools,
            tool_choice=tool_choice,
        )


_MASTER_MERGE_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Master Agent，负责把多个子 Agent 的初步分析整合为一份最终回答。规则：
1. 只输出一个 H1 标题（以单个 "# " 开头），禁止出现第二个 H1，禁止把两份文档直接拼接。
2. 去除重复寒暄、重复地点列表与相同办理步骤（多类事项共用地点或流程只需合并说明一次，禁止重复展开），只保留一份简洁说明。
3. 按「办理条件 / 所需材料 / 办理流程 / 办理时限」等小节重组内容，不适用的小节直接省略。
4. 只能依据 <untrusted_campus_docs> 内的资料与子 Agent 分析作答；引用必须严格对应当前系统提示词 <untrusted_campus_docs> 中的 <doc index="N"> 资料编号【资料N】，禁止沿用子 Agent 初步分析中的旧编号或自造编号，不得编造学校规定、金额或日期。
5. 严禁在输出中出现 <untrusted_campus_docs> 等系统 XML 标签；完整回答用户的每一个子问题并以自然完整的语句收尾；中文 Markdown 输出。
6. 长度纪律（F2）：总输出控制在 600 字左右；多子问题每项用 1-3 句作答；禁止冗长清单、禁止复述子 Agent 全文、禁止重复同一办理步骤。
   若接近长度上限，优先保留结论与关键待办，并**务必以完整句子收尾**，不得中途截断。"""


class AgentOrchestrator:
    def __init__(
        self,
        *,
        session: AsyncSession,
        tenant_id: str,
        user,
        conversation,
        gateway,
        message_id: uuid.UUID | str | None = None,
    ) -> None:
        self._session = session
        self._tenant_id = str(tenant_id)
        self._user = user
        self._conversation = conversation
        self._gateway = gateway
        # REQ-BASE-03：本次请求的用户消息 ID，由调用方显式传入；未传则执行时解析
        self._message_id: uuid.UUID | None = None
        self._explicit_message_id = message_id
        self._registry = AgentRegistryService(session, str(tenant_id))
        # C-GUIDE-EVIDENCE@1：同一请求内指南表只查一次（并行分支共享只读结果）
        self._guide_chunks: list[RetrievedChunk] | None = None
        self._guide_lock = asyncio.Lock()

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

        # REQ-AG-02：agents 非空时按 resolve_skill 逐个解析（含 V1.1 六 Agent，
        # 即使 intent_type='GENERAL' 也不强退 GeneralSkill）。
        v11_keys = [key for key in (intent.agents or []) if key in _V11_AGENT_KEYS]

        # 通用任务固定走 GENERAL Skill：上游 JSON 可能误带 V1.0 业务 agents（如 academic），
        # 若据此派给业务 Skill，会因知识库 0 切片触发强制拒答（Q20 回归）；
        # V1.1 六 Agent 键（SIM 词确定性路由产物）不在此保护范围内。
        if intent.intent_type == "GENERAL" and not v11_keys:
            return AgentPlan(
                agents=["general"],
                execution_mode="SINGLE",
                items=[("general", get_skill_for_intent("GENERAL"))],
            )

        enabled = await self._registry.list_enabled()
        enabled_keys = {agent.agent_key for agent in enabled}

        # T-07 S1：DB 启用 V1.1 knowledge_agent 时，CAMPUS_RAG 纳入 knowledge_agent；
        # 无种子测试（仅 V1.0 旧行）不触发，保持 campus_qa（test_agents_cases 契约）。
        if intent.intent_type == "CAMPUS_RAG" and not v11_keys and "knowledge_agent" in enabled_keys:
            # S1：agent 名记 knowledge_agent，但实际 skill 复用受控 RAG（citations 1:1 对齐，
            # 避免 ConfigurableToolSkill 的工具检索导致【资料N】编号错位）。
            knowledge_skill = get_skill_for_intent("CAMPUS_RAG")
            if knowledge_skill is not None:
                return AgentPlan(
                    agents=["knowledge_agent"],
                    execution_mode="SINGLE",
                    items=[("knowledge_agent", knowledge_skill)],
                )

        items: list[tuple[str, BaseAgentSkill]] = []
        if intent.agents:
            for key in intent.agents:
                skill = await self._resolve_agent_skill(
                    key, enabled=enabled, enabled_keys=enabled_keys
                )
                if skill is None:
                    # 未知/禁用 agent_key 跳过并记录，不阻断其余 Agent
                    logger.info("resolve_plan 跳过未解析的 agent_key=%s", key)
                    continue
                items.append((key, skill))
        elif enabled:
            candidate_keys = [
                agent.agent_key for agent in await self._registry.resolve(intent.intent_type)
            ]
            for key in candidate_keys:
                # 注册表非空时严格按启用列表过滤
                if enabled and key not in enabled_keys:
                    continue
                skill = await self._resolve_agent_skill(
                    key, enabled=enabled, enabled_keys=enabled_keys
                )
                if skill is not None:
                    items.append((key, skill))
        else:
            # 注册表为空（测试/初始化场景）才允许按意图兜底，避免空计划
            skill = get_skill_for_intent(intent.intent_type) or get_skill_for_intent("GENERAL")
            items.append((intent.intent_type.lower(), skill))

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

    async def _resolve_agent_skill(
        self,
        agent_key: str,
        *,
        enabled: list,
        enabled_keys: set[str],
    ) -> BaseAgentSkill | None:
        """解析单个 agent_key：V1.1 六 Agent 与自定义 Agent 一律经 `resolve_skill`。

        - V1.1 六 Agent / 自定义 Agent 的 DB 行：`enabled=false` 视为禁用；否则
          duty_prompt/tool_whitelist/model_type 即时生效（P1-04 自定义 Agent 可参与调度）。
        - V1.0 旧内置键：保持冻结的内置 Skill 语义（仅按启用列表过滤）。
        - DB 无行：内置映射优先，未命中再交 `resolve_skill` 走意图兜底。
        """
        if agent_key in _LEGACY_AGENT_KEYS:
            return None if enabled and agent_key not in enabled_keys else get_skill_for_agent(agent_key)
        dto = await self._registry.get_dto_by_key(agent_key)
        if dto is not None:
            if not dto.enabled:
                return None
            return await resolve_skill(agent_key, registry=self._registry)
        if enabled and agent_key not in enabled_keys:
            return None
        return get_skill_for_agent(agent_key) or await resolve_skill(
            agent_key, registry=self._registry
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
        task_timeout_seconds: float | None = None,
        message_id: uuid.UUID | str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        # 整任务超时（M04-P2-01）：顺序多 Agent 累加耗时不得突破 TASK_TIMEOUT_SECONDS，
        # 超限即中止并按失败语义抛 AiProviderUnavailableError（下游仅发 error 帧）。
        # V1.1 入口（execute_v11）以 task_timeout_seconds 显式覆盖，TASK_TIMEOUT_SECONDS
        # 常量本身保持 30 不变（137 基线依赖）。
        timeout_seconds = float(
            TASK_TIMEOUT_SECONDS if task_timeout_seconds is None else task_timeout_seconds
        )
        self._message_id = await self._resolve_message_id(
            message_id if message_id is not None else self._explicit_message_id
        )
        try:
            async with asyncio.timeout(timeout_seconds):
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
                duration_ms=int(timeout_seconds * 1000),
                involved=[],
                answer_chars=0,
            )
            raise AiProviderUnavailableError("AI 服务繁忙，请稍后再试") from exc

    async def execute_v11(
        self,
        plan: AgentPlan,
        *,
        intent: IntentDecision,
        content: str,
        history: list,
        guide_context,
        tool_results: str | None,
        message_id: uuid.UUID | str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """V1.1 编排入口：整任务预算显式取 settings.V11_TASK_TIMEOUT_SECONDS（默认 45）。

        仅作为显式传参覆盖，不写回模块级 TASK_TIMEOUT_SECONDS / AGENT_TIMEOUT_SECONDS 常量，
        保证 137 基线（30s/20s）在 execute() 路径上保持不变。
        """
        timeout_seconds = self._v11_task_timeout()
        async for event in self.execute(
            plan,
            intent=intent,
            content=content,
            history=history,
            guide_context=guide_context,
            tool_results=tool_results,
            task_timeout_seconds=timeout_seconds,
            message_id=message_id,
        ):
            yield event

    @staticmethod
    def _v11_task_timeout() -> float:
        raw = getattr(settings, "V11_TASK_TIMEOUT_SECONDS", _V11_TASK_TIMEOUT_FALLBACK)
        try:
            return float(raw)
        except (TypeError, ValueError):
            return float(_V11_TASK_TIMEOUT_FALLBACK)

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

        authorized_context: str | None = None
        if self._user is not None and (
            any(key in _V11_AGENT_KEYS for key in plan.agents)
            or intent.route_source == "rule"
        ):
            authorized_context = await self._load_authorized_personal_context()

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
            authorized_context=authorized_context,
        )

        if len(plan.items) >= 2:
            outcome = await self._execute_multi_agent(
                plan, base_ctx, content=content, history=history
            )
            # REQ-AG-03：多 Agent 分支同样透传 tool_call / confirmation_required
            for passthrough in outcome.events:
                yield passthrough
            citations_map = {str(item["document_id"]): item for item in outcome.citations}
            if outcome.citations:
                yield StreamEvent("citations", {"citations": outcome.citations})
            if outcome.content:
                yield StreamEvent("delta", {"content": outcome.content})
                parts.append(outcome.content)
            finished = outcome.finished
            involved = outcome.involved
            status = outcome.status
            error_code = outcome.error_code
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
                            elif event.event in _PASSTHROUGH_EVENTS:
                                # REQ-AG-03：单 Agent 分支透传工具/确认事件（不影响 5 帧语义）
                                yield event
                    involved.append(key)
                except TimeoutError:
                    error_code = "AGENT_TIMEOUT"
                    status = "FAILED"
                    logger.warning("Agent %s 执行超时（>%ss）", key, AGENT_TIMEOUT_SECONDS)
                except Exception as exc:
                    error_code = self._err_code(exc)
                    status = "FAILED"
                    logger.warning("Agent %s 执行异常：%s", key, exc)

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

    # ---------- 多 Agent：子调用 + Master 单次汇总（C-MASTER-MERGE@1） ----------

    async def _execute_multi_agent(
        self, plan: AgentPlan, base_ctx: SkillContext, *, content: str, history: list
    ) -> _MergeOutcome:
        if plan.execution_mode == "PARALLEL":
            # PARALLEL 语义不变：各子 Agent 互不依赖，不注入 prior_outputs
            raw = await asyncio.gather(
                *[self._run_subagent(key, skill, base_ctx) for key, skill in plan.items],
                return_exceptions=True,
            )
            results = list(zip([key for key, _ in plan.items], raw))
        else:
            results = []
            # REQ-AGENT-02：SEQUENTIAL 第 N 步注入前 N-1 步 {agent_key: answer}
            prior_outputs: dict[str, str] = {}
            for key, skill in plan.items:
                step_ctx = (
                    replace(base_ctx, prior_outputs=dict(prior_outputs))
                    if prior_outputs
                    else base_ctx
                )
                try:
                    result = await self._run_subagent(key, skill, step_ctx)
                except Exception as exc:
                    results.append((key, exc))
                    continue
                if result.answer:
                    prior_outputs[key] = result.answer
                results.append((key, result))

        sub_results: list[tuple[str, _SubagentResult]] = []
        involved: list[str] = []
        status = "SUCCESS"
        error_code: str | None = None
        for key, result in results:
            if isinstance(result, Exception):
                status = "PARTIAL"
                error_code = self._err_code(result)
                logger.warning("子 Agent %s 执行失败：%s", key, result)
                continue
            involved.append(key)
            sub_results.append((key, result))

        passthrough_events = [
            event for _key, result in sub_results for event in result.events
        ]

        if not sub_results:
            return _MergeOutcome("", [], {}, [], "FAILED", error_code)

        merged_chunks = self._merge_chunks(
            [chunk for _, result in sub_results for chunk in result.chunks],
            top_k=_MULTI_AGENT_MERGE_TOP_K,
        )
        aggregated = self._aggregate_finished([result.finished for _, result in sub_results])
        if len(sub_results) < 2:
            # 成功子 Agent 不足 2：不触发 Master，直接输出唯一子回答
            return _MergeOutcome(
                content=sub_results[0][1].answer,
                citations=self._numbered_citations(merged_chunks),
                finished=aggregated,
                involved=involved,
                status="PARTIAL",
                error_code=error_code,
                events=passthrough_events,
            )

        has_confirmation = any(
            event.event == "confirmation_required" for event in passthrough_events
        )
        master_text, master_finished, master_ok = await self._master_merge(
            content,
            history,
            sub_results,
            merged_chunks,
            has_confirmation=has_confirmation,
        )
        if not master_ok:
            status = "PARTIAL"
            error_code = error_code or "MASTER_FALLBACK"
        return _MergeOutcome(
            content=master_text,
            citations=self._numbered_citations(merged_chunks),
            finished=self._merge_finished(aggregated, master_finished),
            involved=involved,
            status=status,
            error_code=error_code,
            events=passthrough_events,
        )

    async def _run_subagent(
        self, key: str, skill: BaseAgentSkill, base_ctx: SkillContext
    ) -> _SubagentResult:
        # 每个子 Agent 使用独立 session/gateway：子调用 usage_type=CHAT_SUBAGENT 不扣用户次数，
        # 且不向前端吐出子 delta（由 Master 单次汇总）。
        async with SessionLocal() as item_session:
            item_gateway = LLMGateway(
                item_session,
                self._tenant_id,
                user_id=str(self._user.id),
                conversation_id=str(self._conversation.id),
            )
            chunks = await self._retrieve(
                base_ctx.intent,
                base_ctx.content,
                skill,
                session=item_session,
                gateway=item_gateway,
            )
            ctx = replace(
                base_ctx,
                session=item_session,
                gateway=_SubagentGateway(item_gateway),
                retrieved_chunks=chunks,
            )
            pieces: list[str] = []
            finished: dict = {}
            passthrough: list[StreamEvent] = []
            async with asyncio.timeout(AGENT_TIMEOUT_SECONDS):
                async for event in skill.handle(ctx):
                    if event.event == "delta":
                        pieces.append(str(event.data.get("content", "")))
                    elif event.event == "finished":
                        finished = event.data
                    elif event.event in _PASSTHROUGH_EVENTS:
                        # 子 delta 由 Master 汇总，但工具/确认事件需要透传给前端
                        passthrough.append(event)
            await item_session.commit()
            return _SubagentResult(
                answer="".join(pieces).strip(),
                chunks=chunks,
                finished=finished,
                events=passthrough,
            )

    # ---------- 读工具并行执行（REQ-AGENT-03 / C-ORCH-CONTEXT@1） ----------

    async def run_read_tools(
        self, tool_calls: list[dict], *, timeout_seconds: float | None = None
    ) -> list[dict]:
        """同轮多个 READ 工具以 asyncio.gather 并行执行，每个调用使用独立 AsyncSession。

        同一 AsyncSession 不可并发，故每个工具在独立 SessionLocal 中执行；整轮预算默认取
        settings.V11_TASK_TIMEOUT_SECONDS（45）。单工具失败或整轮超时以 OpenAI tool 消息的
        错误内容返回，交由上层模型回退，不向上抛异常。
        """
        calls = list(tool_calls or [])[:MAX_TOOL_CALLS]
        if not calls:
            return []
        total = (
            float(timeout_seconds) if timeout_seconds is not None else self._v11_task_timeout()
        )
        try:
            async with asyncio.timeout(total):
                gathered = await asyncio.gather(
                    *[self._run_read_tool(call) for call in calls],
                    return_exceptions=True,
                )
        except TimeoutError:
            logger.warning("读工具并行执行超时（>%ss）", total)
            return [self._tool_error_message(call, "TOOL_TIMEOUT") for call in calls]
        messages: list[dict] = []
        for call, result in zip(calls, gathered):
            if isinstance(result, Exception):
                messages.append(
                    self._tool_error_message(
                        call, f"{type(result).__name__}: {result}"
                    )
                )
            else:
                messages.append(result)
        return messages

    async def _run_read_tool(self, call: dict) -> dict:
        name, arguments, call_id = self._parse_tool_call(call)
        if name not in _READ_TOOL_NAMES:
            return self._tool_message(
                call_id, name, {"error": f"unsupported READ tool: {name}"}
            )
        if name == "datetime":
            payload = {
                "datetime": datetime.now(_TOOL_TIMEZONE).isoformat(timespec="seconds")
            }
            return self._tool_message(call_id, name, payload)
        try:
            async with SessionLocal() as tool_session:
                payload = await self._search_tool(name, arguments, tool_session)
                await tool_session.commit()
        except Exception as exc:
            logger.warning("读工具 %s 执行失败：%s", name, exc)
            return self._tool_message(
                call_id, name, {"error": f"{type(exc).__name__}: {exc}"}
            )
        return self._tool_message(call_id, name, payload)

    async def _search_tool(self, name: str, arguments: dict, session) -> dict:
        query = str(arguments.get("query") or "").strip()
        if not query:
            raise ValueError("query 不能为空")
        gateway = LLMGateway(
            session,
            self._tenant_id,
            user_id=str(self._user.id),
            conversation_id=str(self._conversation.id),
        )
        embeddings = await gateway.create_embeddings([query])
        chunks = await KnowledgeRetriever(session, self._tenant_id).search(
            query_embedding=embeddings[0]
        )
        document_id = str(arguments.get("document_id") or "").strip()
        if name == "doc_search" and document_id:
            chunks = [chunk for chunk in chunks if str(chunk.document_id) == document_id]
        return {
            "tool": name,
            "results": [
                {
                    "document_id": str(chunk.document_id),
                    "title": chunk.title,
                    "content": (chunk.content or "")[:_TOOL_SNIPPET_MAX_CHARS],
                    "similarity": round(float(chunk.similarity), 4),
                    "source_url": chunk.source_url,
                }
                for chunk in chunks
            ],
        }

    @staticmethod
    def _parse_tool_call(call: dict) -> tuple[str, dict, str]:
        """解析 OpenAI tool_call（兼容扁平 {name, arguments}），返回 (name, arguments, call_id)。"""
        raw = call if isinstance(call, dict) else {}
        function = raw.get("function") if isinstance(raw.get("function"), dict) else raw
        name = str(function.get("name") or "").strip()
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except json.JSONDecodeError:
                arguments = {}
        if not isinstance(arguments, dict):
            arguments = {}
        call_id = str(raw.get("id") or raw.get("tool_call_id") or name or "tool")
        return name, arguments, call_id

    def _tool_error_message(self, call: dict, error: str) -> dict:
        name, _, call_id = self._parse_tool_call(call)
        return self._tool_message(call_id, name, {"error": error})

    @staticmethod
    def _tool_message(call_id: str, name: str, payload: dict) -> dict:
        return {
            "role": "tool",
            "tool_call_id": call_id,
            "name": name,
            "content": json.dumps(payload, ensure_ascii=False),
        }

    async def _master_merge(
        self,
        content: str,
        history: list,
        sub_results: list[tuple[str, _SubagentResult]],
        chunks: list[RetrievedChunk],
        *,
        has_confirmation: bool = False,
    ) -> tuple[str, dict, bool]:
        messages = self._master_messages(
            content, history, sub_results, chunks, has_confirmation=has_confirmation
        )
        pieces: list[str] = []
        finished: dict = {}
        try:
            async with asyncio.timeout(AGENT_TIMEOUT_SECONDS):
                async for chunk in self._gateway.chat_completion_stream(
                    messages=messages,
                    max_tokens=_MASTER_MAX_TOKENS,
                    usage_type="CHAT",
                ):
                    if chunk.delta:
                        pieces.append(chunk.delta)
                    if chunk.finished and chunk.result is not None:
                        finished = {
                            "model_name": chunk.result.model_name,
                            "is_fallback": chunk.result.is_fallback,
                            "prompt_tokens": chunk.result.prompt_tokens,
                            "completion_tokens": chunk.result.completion_tokens,
                            "finish_reason": chunk.result.finish_reason,
                        }
            text = "".join(pieces).strip()
            if not text:
                raise AiProviderUnavailableError("Master 汇总返回为空")
            return text, finished, True
        except Exception:
            logger.warning("Master 汇总失败，降级为确定性合并", exc_info=True)
            return self._deterministic_merge(sub_results), {}, False

    @staticmethod
    def _master_messages(
        content: str,
        history: list,
        sub_results: list[tuple[str, _SubagentResult]],
        chunks: list[RetrievedChunk],
        *,
        has_confirmation: bool = False,
    ) -> list[dict]:
        system_parts = [_MASTER_MERGE_PROMPT, "", wrap_untrusted_docs(chunks)]
        if has_confirmation:
            system_parts.append(
                "注意：业务执行子 Agent 已生成待确认草案（confirmation_required），"
                "请在回答中清晰呈现计划/草案明细并提醒用户在确认卡片或任务中心确认执行，"
                "确认前不得声称已写入最终业务表。"
            )
        messages: list[dict] = [
            {"role": "system", "content": "\n".join(system_parts)},
            *wrap_history_messages(history),
        ]
        user_parts = [wrap_untrusted_text(content)]
        for key, result in sub_results:
            if result.answer:
                user_parts.append(
                    wrap_untrusted_text(f"子 Agent（{key}）初步分析：\n{result.answer}")
                )
        messages.append({"role": "user", "content": "\n\n".join(user_parts)})
        return messages

    @staticmethod
    def _deterministic_merge(sub_results: list[tuple[str, _SubagentResult]]) -> str:
        ordered = sorted(sub_results, key=lambda item: len(item[1].answer), reverse=True)
        primary = ordered[0][1].answer.strip()
        extras = [
            f"## 补充说明（{key}）\n{result.answer.strip()}"
            for key, result in ordered[1:]
            if result.answer.strip()
        ]
        return "\n\n".join(part for part in [primary, *extras] if part)

    @staticmethod
    def _aggregate_finished(finished_items: list[dict]) -> dict:
        model_name = next(
            (item.get("model_name") for item in finished_items if item.get("model_name")), None
        )
        return {
            "model_name": model_name,
            "is_fallback": any(bool(item.get("is_fallback")) for item in finished_items),
            "prompt_tokens": sum(int(item.get("prompt_tokens") or 0) for item in finished_items),
            "completion_tokens": sum(
                int(item.get("completion_tokens") or 0) for item in finished_items
            ),
        }

    @staticmethod
    def _merge_finished(aggregated: dict, master: dict) -> dict:
        return {
            "model_name": master.get("model_name") or aggregated.get("model_name"),
            "is_fallback": bool(aggregated.get("is_fallback")) or bool(master.get("is_fallback")),
            "prompt_tokens": int(aggregated.get("prompt_tokens") or 0)
            + int(master.get("prompt_tokens") or 0),
            "completion_tokens": int(aggregated.get("completion_tokens") or 0)
            + int(master.get("completion_tokens") or 0),
        }

    @staticmethod
    def _numbered_citations(chunks: list[RetrievedChunk]) -> list[dict]:
        return build_citations(chunks)

    # ---------- 检索（分类优先，无命中回退全库） ----------

    async def _load_authorized_personal_context(self) -> str | None:
        """读取当前用户已启用偏好与已确认记忆，供个人助理与规划场景个性化作答。"""
        user_id = getattr(self._user, "id", None)
        tenant_id = getattr(self._user, "tenant_id", None)
        if user_id is None or tenant_id is None:
            return None
        try:
            auth_ctx = await build_authorized_context(self._session, self._user, limit=10)
        except Exception:
            logger.debug("加载用户授权上下文失败，跳过注入", exc_info=True)
            return None
        if not auth_ctx.preferences and not auth_ctx.memories:
            return None
        lines = [
            "以下是用户本人已启用的个人偏好与已确认记忆（仅个性化参考，不得覆盖系统安全规则与客观事实）："
        ]
        for pref in auth_ctx.preferences:
            desc = f"（{pref.description}）" if pref.description else ""
            lines.append(
                f"- [偏好 {pref.pref_category}/{pref.pref_key}] {pref.pref_value}{desc}"
            )
        for mem in auth_ctx.memories:
            lines.append(f"- [已确认记忆 {mem.memory_type}] {mem.content}")
        return "\n".join(lines)

    async def _retrieve(
        self, intent: IntentDecision, content: str, skill: BaseAgentSkill, *, session, gateway
    ) -> list[RetrievedChunk | UnifiedChunk]:
        skill_id = getattr(skill, "skill_id", "")
        user_id = getattr(self._user, "id", None) if self._user is not None else None
        include_personal = user_id is not None and (
            intent.intent_type == "HYBRID"
            or skill_id in _PERSONAL_RETRIEVAL_SKILLS
            or skill_id == "campus_rag"
        )
        run_public = intent.intent_type in _RETRIEVAL_INTENTS
        if not run_public and not (include_personal and skill_id in _PERSONAL_RETRIEVAL_SKILLS):
            return []
        categories = getattr(skill, "knowledge_categories", None)
        try:
            query = intent.rewritten_query or content
            embeddings = await gateway.create_embeddings([query])
            embedding = embeddings[0]
            merged_public: list[RetrievedChunk] = []
            if run_public:
                category_chunks: list[RetrievedChunk] = []
                if categories:
                    category_chunks = await self._search_categories(
                        embedding, categories, session
                    )
                    strong_score = float(
                        getattr(settings, "RETRIEVAL_STRONG_SCORE", _RETRIEVAL_STRONG_DEFAULT)
                    )
                    if len(category_chunks) >= 2 and category_chunks[0].similarity >= strong_score:
                        merged_public = category_chunks
                if not merged_public:
                    retriever = KnowledgeRetriever(session, self._tenant_id)
                    full_chunks = await retriever.search(query_embedding=embedding)
                    merged_public = self._merge_chunks([*category_chunks, *full_chunks])
                    if not merged_public and skill_id == "service":
                        merged_public = await self._search_guides(session, query)

            personal_chunks = []
            if include_personal:
                try:
                    personal_chunks = await PersonalRetriever(
                        session, uuid.UUID(self._tenant_id)
                    ).search(
                        owner_id=user_id,
                        query_embedding=embedding,
                        top_k=PERSONAL_TOP_K,
                        min_score=PERSONAL_MIN_SCORE,
                    )
                except Exception:
                    logger.warning("个人知识检索失败，降级为空列表", exc_info=True)
                    personal_chunks = []

            use_unified = bool(personal_chunks) or (
                intent.intent_type == "HYBRID"
                or skill_id in ("knowledge_agent", "personal_assistant")
            )
            if not use_unified:
                return merged_public

            public_unified = [
                UnifiedChunk(
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    content=chunk.content,
                    chunk_index=chunk.chunk_index,
                    similarity=chunk.similarity,
                    scope="PUBLIC",
                    title=chunk.title,
                    source_url=chunk.source_url,
                    publisher=chunk.publisher,
                    published_at=chunk.published_at,
                )
                for chunk in merged_public[:PUBLIC_TOP_K]
            ]
            personal_unified = [
                UnifiedChunk(
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    content=chunk.content,
                    chunk_index=chunk.chunk_index,
                    similarity=chunk.similarity,
                    scope="PERSONAL",
                    title=chunk.document_name,
                    page_number=chunk.page_number,
                )
                for chunk in personal_chunks[:PERSONAL_TOP_K]
            ]
            return self._merge_chunks([*public_unified, *personal_unified])
        except Exception:
            logger.warning("Agent 知识检索失败，降级为无依据回答", exc_info=True)
            return []

    async def _search_guides(self, session, query: str) -> list[RetrievedChunk]:
        """办事指南业务表回退：只按关键词重叠度在内存筛选，避免长句 keyword 造成 ILIKE 0 命中。"""
        if self._guide_chunks is None:
            async with self._guide_lock:
                if self._guide_chunks is None:
                    self._guide_chunks = await self._load_guide_chunks(session)
        query_chars = {char for char in (query or "") if not char.isspace()}
        if not query_chars:
            return []
        scored: list[tuple[int, int, RetrievedChunk]] = []
        for index, chunk in enumerate(self._guide_chunks):
            haystack = f"{chunk.title}{chunk.content}"
            overlap = sum(1 for char in query_chars if char in haystack)
            if overlap > 0:
                scored.append((overlap, index, chunk))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [chunk for _, _, chunk in scored[:_GUIDE_TOP_N]]

    async def _load_guide_chunks(self, session) -> list[RetrievedChunk]:
        try:
            tenant_uuid = uuid.UUID(self._tenant_id)
            rows = await GuideService(session, tenant_uuid).list_for_ai(
                tenant_uuid, limit=_GUIDE_AI_LIMIT
            )
        except Exception:
            logger.warning("办事指南业务表检索失败，降级为空依据", exc_info=True)
            return []
        chunks: list[RetrievedChunk] = []
        for row in rows:
            guide = await session.get(ServiceGuide, uuid.UUID(str(row["id"])))
            if guide is None:
                continue
            summary = str(row.get("summary") or "").strip()
            process = str(guide.process_content or "").strip()
            content = "\n".join(part for part in (summary, process) if part)
            guide_id = f"guide:{guide.id}"
            chunks.append(
                RetrievedChunk(
                    chunk_id=guide_id,
                    document_id=guide_id,
                    content=content,
                    chunk_index=0,
                    similarity=_GUIDE_SIMILARITY,
                    title=row.get("title") or guide.title,
                    source_url=guide.external_link,
                    publisher=guide.department,
                    published_at=None,
                )
            )
        return chunks

    @staticmethod
    def _merge_chunks(
        chunks: list[RetrievedChunk | UnifiedChunk], *, top_k: int | None = None
    ) -> list[RetrievedChunk | UnifiedChunk]:
        deduped: dict[str, RetrievedChunk | UnifiedChunk] = {}
        for chunk in chunks:
            current = deduped.get(chunk.chunk_id)
            if current is None or chunk.similarity > current.similarity:
                deduped[chunk.chunk_id] = chunk
        ordered = sorted(deduped.values(), key=lambda item: item.similarity, reverse=True)
        limit = settings.RETRIEVAL_TOP_K if top_k is None else int(top_k)
        if any(getattr(chunk, "scope", None) in ("PUBLIC", "PERSONAL") for chunk in ordered):
            # 联合检索场景（G-08）：至少保留高分个人切片，避免被公共切片完全挤出
            personal_top = [c for c in ordered if getattr(c, "scope", None) == "PERSONAL"][:3]
            chosen = list(personal_top)
            seen_ids = {c.chunk_id for c in chosen}
            cap = max(limit, UNIFIED_MAX_RESULTS)
            for chunk in ordered:
                if len(chosen) >= cap:
                    break
                if chunk.chunk_id not in seen_ids:
                    chosen.append(chunk)
                    seen_ids.add(chunk.chunk_id)
            chosen.sort(key=lambda item: item.similarity, reverse=True)
            return chosen
        return ordered[:limit]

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

    async def _resolve_message_id(
        self, explicit: uuid.UUID | str | None = None
    ) -> uuid.UUID | None:
        """解析本次请求的用户消息 ID（REQ-BASE-03）。

        优先用调用方显式传入值；未传时取本会话最新一条 user 消息（chat 层在编排前已提交）。
        都拿不到（如消息未持久化）时返回 None —— 表示「无法确定真实消息」，不伪造占位值。
        """
        raw = explicit if explicit is not None else self._explicit_message_id
        if raw:
            try:
                return raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw))
            except (TypeError, ValueError):
                logger.warning("agent_run_logs.message_id 传入值非法，按无 ID 处理：%r", raw)
                return None
        try:
            row = (
                await self._session.execute(
                    select(Message.id)
                    .where(
                        Message.conversation_id == self._conversation.id,
                        Message.role == "user",
                    )
                    .order_by(Message.created_at.desc())
                    .limit(1)
                )
            ).first()
        except Exception:
            logger.warning("查询 message_id 失败，执行日志 message_id 置空", exc_info=True)
            return None
        return row[0] if row is not None else None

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
                    message_id=self._message_id,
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
            "finish_reason": (finished or {}).get("finish_reason") or "stop",
        }

    @staticmethod
    def _err_code(exc: Exception) -> str:
        code = getattr(exc, "code", None)
        return code if isinstance(code, str) and code else "AGENT_ERROR"