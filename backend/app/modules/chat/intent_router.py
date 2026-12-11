"""Hybrid 意图路由（ARCHITECTURE.md §7.1）：关键词快速通道 + 结合最近 4 轮上下文的轻量 LLM 分类。

输出七类 intent 与补全指代后的改写检索词（rewritten_query）；
LLM 分类失败或输出不合法时确定性兜底（GENERAL）。分类调用 usage_type='INTENT_ROUTER'，
不占当日 CHAT 额度。
"""

import json
import logging
import re
from dataclasses import dataclass

from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.chat.prompts import INTENT_SYSTEM_PROMPT

logger = logging.getLogger(__name__)

INTENT_WHITELIST = (
    "CAMPUS_RAG",
    "SERVICE_GUIDE",
    "ACADEMIC",
    "CAMPUS_LIFE",
    "HYBRID",
    "GENERAL",
    "OUT_OF_SCOPE_PRIVATE",
)

# 校园专属事实关键词（命中 → 免 LLM 快速通道）
CAMPUS_KEYWORDS = (
    "学生证", "校园卡", "一卡通", "饭卡", "教务", "教务处", "选课", "退课", "补选", "抢课",
    "成绩单", "学分", "绩点", "gpa",
    "奖学金", "助学金", "助学贷款", "勤工俭学", "评优", "评奖",
    "宿舍", "寝室", "住宿", "调宿", "断电", "热水",
    "食堂", "图书馆", "借书", "自习室", "占座",
    "学籍", "休学", "复学", "转专业", "降级", "退学", "毕业", "结业", "学位", "开题", "答辩",
    "实习", "实践学分", "保研", "考研", "四六级", "英语四级", "英语六级", "计算机等级",
    "请假", "销假", "报修", "盖章", "证明", "档案", "户口",
    "缴费", "学费", "住宿费", "网费", "电费", "医保", "体检", "校医院", "报销",
    "社团", "学生会", "竞赛", "校历", "开学", "放假", "寒暑假", "考试安排", "补考", "重修",
    "云南财经大学", "ynufe", "呈贡校区", "龙泉校区",
)

# 办事流程类提示词（与校园关键词同时命中 → SERVICE_GUIDE）
GUIDE_HINTS = (
    "怎么办", "怎么办理", "如何办理", "如何申请", "怎么申请", "办理流程", "流程", "手续",
    "材料", "去哪", "在哪里办", "在哪办", "找谁", "需要什么", "怎么开", "如何开",
)

# 已授权的模拟业务（个人演示数据）词表：命中即确定性路由到 6 Agent 之一，不经 LLM，
# 且判定顺序先于 PRIVATE_HINTS（V1.1 契约 C-INTENT-BOUNDARY@1）。
SIM_PERSONAL_HINTS = (
    "我的课表", "我的日程", "我的学习计划", "我的任务", "我的作业",
    "我的报修", "我的通知", "模拟成绩", "模拟课表", "演示数据",
    "教学任务", "班级通知",
)

# SIM 词 → (匹配词根, agent_key, intent_type)；有序匹配、先命中先得。
# 词根比 SIM_PERSONAL_HINTS 略宽（学习计划/任务/作业），以便"我的日程和学习计划"
# 这类组合问句归 personal_assistant，而单独的"我的日程"仍归 student_agent；
# "教学任务"须排在"任务"之前。intent_type 仅取 GENERAL/ACADEMIC/SERVICE_GUIDE，白名单不扩充。
SIM_AGENT_ROUTING = (
    ("教学任务", "teacher_agent", "ACADEMIC"),
    ("班级通知", "teacher_agent", "GENERAL"),
    ("学习计划", "personal_assistant", "GENERAL"),
    ("任务", "personal_assistant", "GENERAL"),
    ("作业", "personal_assistant", "GENERAL"),
    ("演示数据", "personal_assistant", "GENERAL"),
    ("我的课表", "student_agent", "ACADEMIC"),
    ("模拟课表", "student_agent", "ACADEMIC"),
    ("我的日程", "student_agent", "GENERAL"),
    ("模拟成绩", "student_agent", "ACADEMIC"),
    ("我的报修", "student_agent", "SERVICE_GUIDE"),
    ("我的通知", "teacher_agent", "GENERAL"),
)

# 个人实时数据（需对接校内私有业务库）特征 → OUT_OF_SCOPE_PRIVATE 确定性拦截
PRIVATE_HINTS = (
    "我的成绩", "我的绩点", "我的课表", "我的档案", "我的学籍", "我的奖学金",
    "一卡通余额", "饭卡余额", "卡内余额", "我的余额", "查成绩", "查余额",
    "我的钱包", "到账了吗", "我的教务密码", "查我的",
)

_PRIVATE_PATTERNS = (
    re.compile(
        r"(?:我|本人|自己)(?:的)?\s*(?:期末|平时|各科|所有|本学期)?\s*"
        r"(?:成绩|分数|绩点|gpa\s*排名|gpa|班级排名|排名|课表|选课结果|档案|学籍|"
        r"教务密码|一卡通余额|饭卡余额|卡内余额|余额|钱包)"
    ),
    re.compile(
        r"(?:查一下|查询|帮我查|查查|看看)(?:一下)?(?:我|本人|自己)"
        r"[^。！？\n]{0,16}(?:成绩|绩点|gpa|排名|课表|余额|档案|学籍|密码)"
    ),
)

# 教务/学业事务关键词 → ACADEMIC（选课、考试、学籍、奖助、毕业等）
ACADEMIC_KEYWORDS = (
    "选课", "退课", "补选", "抢课", "学分", "绩点", "gpa", "培养方案", "教学计划",
    "考试安排", "补考", "重修", "缓考", "成绩单", "学籍", "休学", "复学", "转专业",
    "降级", "退学", "毕业", "结业", "学位", "开题", "答辩", "保研", "考研",
    "奖学金", "助学金", "助学贷款", "评奖", "评优", "勤工俭学", "四六级", "计算机等级",
)

# 校园生活服务关键词 → CAMPUS_LIFE（食堂、宿舍、网络、校历、场馆等）
LIFE_KEYWORDS = (
    "食堂", "饭菜", "宿舍", "寝室", "住宿", "调宿", "断电", "热水", "洗衣机", "空调",
    "校园网", "网络", "网费", "校历", "场馆", "体育馆", "图书馆开放", "快递", "超市",
    "校医院", "体检", "校园卡充值", "一卡通充值",
)


@dataclass
class IntentDecision:
    """意图路由结果：intent_type ∈ 白名单；rewritten_query 为补全指代后的检索词。

    agents / execution_mode 为阶段 6 可选扩展（Master 调度计划）；缺省由编排层按意图推导。
    route_source 标记决策来源，确定性规则命中时为 "rule"，供 meta 帧透出（缺省不出现）。
    """

    intent_type: str
    rewritten_query: str
    agents: list[str] | None = None
    execution_mode: str | None = None
    route_source: str | None = None


# 多轮指代旁路（Q18）：history 非空且短问题含指代词时，跳过快速通道交 LLM 改写
PRONOUN_HINTS = ("它", "这个", "该", "那", "上面")
QUICK_ROUTE_PRONOUN_MAX_LEN = 30


def _should_bypass_quick_route(history: list, content: str) -> bool:
    """多轮短问句含指代词 → 需要结合上下文消解，跳过关键词快速通道。"""
    if not history:
        return False
    stripped = content.strip()
    if len(stripped) >= QUICK_ROUTE_PRONOUN_MAX_LEN:
        return False
    return any(p in stripped for p in PRONOUN_HINTS)


def sim_route(content: str) -> IntentDecision | None:
    """已授权模拟业务的确定性路由：命中返回带 agents + route_source="rule" 的决策，未命中 None。

    调用方必须在 PRIVATE 判定之前调用（"我的课表"等词同时出现在 PRIVATE_HINTS 中）。
    """
    haystack = content.strip().lower()
    for hint, agent_key, intent_type in SIM_AGENT_ROUTING:
        if hint in haystack:
            return IntentDecision(
                intent_type=intent_type,
                rewritten_query=content,
                agents=[agent_key],
                execution_mode="SINGLE",
                route_source="rule",
            )
    return None


def quick_route(content: str) -> str | None:
    """确定性关键词快速通道：仅处理高置信度情形，未命中返回 None 交由 LLM 分类。"""
    haystack = content.strip().lower()
    sim = sim_route(content)
    if sim is not None:
        return sim.intent_type
    if any(k in haystack for k in PRIVATE_HINTS) or any(p.search(haystack) for p in _PRIVATE_PATTERNS):
        return "OUT_OF_SCOPE_PRIVATE"
    campus_hit = any(k in haystack for k in CAMPUS_KEYWORDS)
    if campus_hit and any(h in haystack for h in GUIDE_HINTS):
        return "SERVICE_GUIDE"
    if any(k in haystack for k in ACADEMIC_KEYWORDS):
        return "ACADEMIC"
    if any(k in haystack for k in LIFE_KEYWORDS):
        return "CAMPUS_LIFE"
    if campus_hit:
        return "CAMPUS_RAG"
    return None


def derive_plan(intent_type: str, content: str) -> tuple[list[str], str]:
    """按意图推导 Master 调度计划（agents 列表 + execution_mode）。"""
    if intent_type == "ACADEMIC":
        return ["academic"], "SINGLE"
    if intent_type == "CAMPUS_LIFE":
        return ["campus_life"], "SINGLE"
    if intent_type == "CAMPUS_RAG":
        return ["campus_qa"], "SINGLE"
    if intent_type == "HYBRID":
        return ["campus_qa"], "SINGLE"
    if intent_type == "SERVICE_GUIDE":
        haystack = content.strip().lower()
        if any(k in haystack for k in ACADEMIC_KEYWORDS):
            return ["academic", "service"], "SEQUENTIAL"
        if any(k in haystack for k in LIFE_KEYWORDS):
            return ["service", "campus_life"], "SEQUENTIAL"
        return ["service"], "SINGLE"
    return [], "SINGLE"


async def route_intent(
    *,
    gateway: LLMGateway,
    history: list,
    content: str,
    guide_context=None,
) -> IntentDecision:
    """结合最近 4 轮上下文路由意图：SIM 词 → 关键词快速通道 → 轻量 LLM 分类。

    SIM 判定先于 PRIVATE，且不受多轮指代旁路影响（业务授权不依赖上下文消解）。
    """
    sim = sim_route(content)
    if sim is not None:
        return sim
    quick = None if _should_bypass_quick_route(history, content) else quick_route(content)
    if quick is not None:
        agents, mode = derive_plan(quick, content)
        return IntentDecision(
            intent_type=quick, rewritten_query=content, agents=agents, execution_mode=mode
        )

    prompt_parts: list[str] = []
    history_block = _build_history_block(history)
    if history_block:
        prompt_parts.append(history_block)
    if guide_context is not None:
        prompt_parts.append(
            f"用户正在查看办事指南《{guide_context.title}》，当前问题与该指南直接相关。"
        )
    prompt_parts.append(f"当前用户问题：{content}")

    try:
        result = await gateway.chat_completion(
            messages=[
                {"role": "system", "content": INTENT_SYSTEM_PROMPT},
                {"role": "user", "content": "\n".join(prompt_parts)},
            ],
            temperature=0.0,
            max_tokens=200,
            usage_type="INTENT_ROUTER",
        )
        decision = _parse_intent_output(result.content, fallback_query=content)
        if decision is not None:
            agents, mode = derive_plan(decision.intent_type, content)
            decision.agents = decision.agents or agents
            decision.execution_mode = decision.execution_mode or mode
            return decision
    except Exception:
        logger.warning("意图路由 LLM 分类失败，回退 GENERAL", exc_info=True)
    return IntentDecision(
        intent_type="GENERAL", rewritten_query=content, agents=[], execution_mode="SINGLE"
    )


def _build_history_block(history: list) -> str:
    """最近 4 轮对话摘要块（每条截断 200 字，防止意图分类 prompt 膨胀）。"""
    if not history:
        return ""
    lines = ["以下是最近的对话记录（仅用于理解上下文与指代）："]
    for message in history:
        role = "用户" if message.role == "user" else "助手"
        lines.append(f"{role}：{message.content[:200]}")
    return "\n".join(lines)


def _parse_intent_output(raw: str, *, fallback_query: str) -> IntentDecision | None:
    """容错解析模型 JSON 输出：intent 必须在白名单内，rewritten_query 缺省回退原句。"""
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match is None:
        return None
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    intent = str(payload.get("intent", "")).strip().upper()
    if intent not in INTENT_WHITELIST:
        return None
    rewritten = str(payload.get("rewritten_query") or "").strip() or fallback_query
    raw_agents = payload.get("agents")
    agents = [str(a) for a in raw_agents] if isinstance(raw_agents, list) else None
    mode = payload.get("execution_mode")
    if mode not in ("SINGLE", "SEQUENTIAL", "PARALLEL"):
        mode = None
    return IntentDecision(
        intent_type=intent, rewritten_query=rewritten, agents=agents, execution_mode=mode
    )