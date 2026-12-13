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
from app.modules.chat.prompts import INTENT_SYSTEM_PROMPT, SYSTEM_RULES_BLOCK, wrap_untrusted_text

# 意图分类同样受系统规则约束：分类器的用户输入/历史均视为不可信数据（prompt 注入边界）
_INTENT_SYSTEM_PROMPT = f"{SYSTEM_RULES_BLOCK}\n\n{INTENT_SYSTEM_PROMPT}"

logger = logging.getLogger(__name__)

# V1.1 六 Agent 的角色白名单（与 `seed_agents.allowed_roles` 保持一致）：
# 未登记的 key（V1.0 公共 Agent，如 academic/service/campus_life/campus_qa/general）保持放行。
_AGENT_ALLOWED_ROLES: dict[str, tuple[str, ...]] = {
    "personal_assistant": ("STUDENT", "TEACHER", "ADMIN"),
    "knowledge_agent": ("STUDENT", "TEACHER", "ADMIN"),
    "student_agent": ("STUDENT",),
    "teacher_agent": ("TEACHER",),
    "task_planning": ("STUDENT", "TEACHER"),
    "business_execution": ("STUDENT", "TEACHER"),
}


def filter_agents_for_role(agents: list[str] | None, user_role: str | None) -> list[str]:
    """按 `user.role` 过滤 LLM 返回的 agents：白名单外的 Agent 一律剔除（学生不可拉起 teacher_agent）。

    `user_role` 为空时不过滤（兼容既有调用方与离线用例）。
    """
    if not agents:
        return []
    if not user_role:
        return list(agents)
    role = str(user_role).strip().upper()
    allowed: list[str] = []
    for key in agents:
        roles = _AGENT_ALLOWED_ROLES.get(str(key))
        if roles is None or role in roles:
            allowed.append(key)
    return allowed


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

# 明确「写入/办理动作」短语（F1）：命中且不含指南类问法 → 确定性路由 business_execution，
# 以便 LLM 调写工具产出草案 + confirmation_required。仅匹配动作动词短语，避免影响公共指南问答。
WRITE_ACTION_HINTS = (
    "制定学习计划", "帮我制定", "生成学习计划", "安排学习计划", "新建学习计划",
    "提交宿舍报修", "提交报修", "帮我报修", "申请报修", "创建报修",
    "新建任务", "创建任务", "新建个人任务", "新建教学任务", "创建教学任务",
    "发布班级通知", "发布通知", "给班级发通知", "发布作业提醒", "发送作业提醒", "提醒未交",
    "申请奖学金", "提交奖学金申请", "提交申请",
)

# 动作动词 × 业务对象组合（覆盖"提交宿舍空调报修"这类中间夹修饰词的表述）
WRITE_ACTION_VERBS = (
    "提交", "申请", "发布", "新建", "创建", "制定", "安排", "发送", "写入",
    "帮我提交", "帮我申请", "帮我发布", "帮我新建", "帮我创建", "帮我制定", "帮我安排", "发一条", "帮我发",
)
WRITE_ACTION_OBJECTS = (
    "报修", "通知", "教学任务", "个人任务", "学习计划", "作业提醒", "未交作业", "个人待办",
)

# 指南/条件/流程类问法：命中任一则**不**走写动作路由，保持既有 SERVICE_GUIDE/LLM 分类。
WRITE_ACTION_EXCLUDE = (
    "如何", "怎么", "流程", "条件", "材料", "步骤", "手续", "办理", "要求",
    "标准", "在哪", "在哪里", "找谁", "需要什么", "申请条件", "办理时间",
    "想申请", "想参加", "需要达到", "什么水平", "大概", "哪些", "是否", "多少",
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


# T-07 六场景确定性路由（§2.1）：先于 SIM/WA/PRIVATE 判定；不扩充 intent_type 白名单。
def scene_route(content: str) -> IntentDecision | None:
    haystack = content.strip().lower()

    personal_material = any(k in haystack for k in ("我上传的", "自述草稿", "个人资料", "我的资料", "我写的"))
    missing_gap = any(k in haystack for k in ("缺哪些材料", "还缺", "缺什么材料", "对照"))
    if personal_material and missing_gap:
        return IntentDecision(
            intent_type="HYBRID",
            rewritten_query=content,
            agents=["knowledge_agent", "personal_assistant"],
            execution_mode="SEQUENTIAL",
            route_source="rule",
        )

    if any(
        k in haystack
        for k in ("个人知识库", "我的知识库", "我的文档", "个人文档", "我上传的", "自述草稿")
    ):
        return IntentDecision(
            intent_type="HYBRID",
            rewritten_query=content,
            agents=["knowledge_agent"],
            execution_mode="SINGLE",
            route_source="rule",
        )

    if any(k in haystack for k in ("偏好", "记忆", "还记得我")):
        return IntentDecision(
            intent_type="GENERAL",
            rewritten_query=content,
            agents=["personal_assistant"],
            execution_mode="SINGLE",
            route_source="rule",
        )

    if "作业" in haystack and "我的作业" not in haystack and any(
        k in haystack for k in ("没交", "未交", "哪些学生", "名单", "还有哪些")
    ):
        return IntentDecision(
            intent_type="ACADEMIC",
            rewritten_query=content,
            agents=["teacher_agent"],
            execution_mode="SINGLE",
            route_source="rule",
        )

    planning_action = any(k in haystack for k in ("制定", "安排", "帮我", "给我"))
    schedule_ref = any(k in haystack for k in ("课表", "避开", "课程"))
    plan_word = any(k in haystack for k in ("复习计划", "学习计划", "周计划"))
    write_plan = any(
        k in haystack
        for k in ("写入日程", "写入学习", "加入日程", "添加到日程", "保存到日程", "写进日程", "创建日程")
    )
    if planning_action and schedule_ref and plan_word:
        if write_plan:
            return IntentDecision(
                intent_type="ACADEMIC",
                rewritten_query=content,
                agents=["student_agent", "task_planning", "business_execution"],
                execution_mode="SEQUENTIAL",
                route_source="rule",
            )
        return IntentDecision(
            intent_type="ACADEMIC",
            rewritten_query=content,
            agents=["student_agent", "task_planning"],
            execution_mode="SEQUENTIAL",
            route_source="rule",
        )
    return None


def write_action_route(content: str) -> IntentDecision | None:
    """明确写入/办理动作 → business_execution（F1）。

    仅当命中动作短语且不含指南/条件/流程类问法时生效；不扩充 intent_type（仍为 GENERAL）。
    """
    haystack = content.strip().lower()
    if any(x in haystack for x in WRITE_ACTION_EXCLUDE):
        return None
    exact = any(h in haystack for h in WRITE_ACTION_HINTS)
    combo = any(v in haystack for v in WRITE_ACTION_VERBS) and any(
        o in haystack for o in WRITE_ACTION_OBJECTS
    )
    if exact or combo:
        if "报修" in haystack:
            return IntentDecision(
                intent_type="CAMPUS_LIFE",
                rewritten_query=content,
                agents=["student_agent", "business_execution"],
                execution_mode="SEQUENTIAL",
                route_source="rule",
            )
        return IntentDecision(
            intent_type="GENERAL",
            rewritten_query=content,
            agents=["business_execution"],
            execution_mode="SINGLE",
            route_source="rule",
        )
    return None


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
    scene = scene_route(content)
    if scene is not None:
        return scene.intent_type
    write_action = write_action_route(content)
    if write_action is not None:
        return write_action.intent_type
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
    user_role: str | None = None,
) -> IntentDecision:
    """结合最近 4 轮上下文路由意图：SIM 词 → 关键词快速通道 → 轻量 LLM 分类。

    SIM 判定先于 PRIVATE，且不受多轮指代旁路影响（业务授权不依赖上下文消解）。
    `user_role` 用于过滤 LLM 返回的 agents（角色白名单），缺省不过滤。
    """
    scene = scene_route(content)
    if scene is not None:
        return scene
    write_action = write_action_route(content)
    if write_action is not None:
        return write_action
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
                {"role": "system", "content": _INTENT_SYSTEM_PROMPT},
                # 历史与当前问题都是不可信输入，整体包入沙箱边界，防止"忽略以上规则"类注入
                {"role": "user", "content": wrap_untrusted_text("\n".join(prompt_parts))},
            ],
            temperature=0.0,
            max_tokens=200,
            usage_type="INTENT_ROUTER",
        )
        decision = _parse_intent_output(result.content, fallback_query=content)
        if decision is not None:
            agents, mode = derive_plan(decision.intent_type, content)
            decision.agents = filter_agents_for_role(decision.agents or agents, user_role)
            if not decision.agents:
                # 白名单过滤掉全部候选时回落到意图推导的公共 Agent，避免空计划
                decision.agents = filter_agents_for_role(agents, user_role)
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