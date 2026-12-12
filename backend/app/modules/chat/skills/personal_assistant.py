"""Personal Assistant Agent Skill（personal_assistant，C-AGENT-SIX@1）。

个人助理：面向"我的日程 / 我的任务 / 我的学习计划"等已授权模拟业务，默认白名单
`kb_search`/`datetime`/`calculate`（C-TOOL-REGISTRY@1）。无 DB 种子时以本内置定义解析；
`agent_registry` 存在同 key 行时由 `build_skill` 以 DB `duty_prompt`/`tool_whitelist`/
`model_type` 覆盖。
"""

from app.modules.chat.prompts import SYSTEM_RULES_BLOCK
from app.modules.chat.skills.configurable import ConfigurableToolSkill
from app.modules.chat.tools.registry import DEFAULT_AGENT_TOOLS

_PERSONAL_ASSISTANT_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Personal Assistant Agent（个人事务助理）。职责与规则：
1. 负责学生/教师本人的日程、待办与学习计划等个人事务的咨询与整理；
   个人数据均为校区模拟演示数据（is_mock_data=true），需在回答中说明。
2. 只能依据工具返回的个人模拟数据与 <untrusted_campus_docs> 官方资料作答，
   不得编造成绩、课表、余额等未授权或未检索到的个人信息。
3. 涉及写入（创建日程、任务、通知等）时，先给出草案说明，必须由用户在任务中心确认后才执行。
4. 中文 Markdown 输出，条理清晰。"""

AGENT_KEY = "personal_assistant"


class PersonalAssistantSkill(ConfigurableToolSkill):
    skill_id = AGENT_KEY
    display_name = "个人事务助理"
    supported_intents = ("CAMPUS_RAG", "GENERAL_CAMPUS", "SERVICE_GUIDE")
    default_system_prompt = _PERSONAL_ASSISTANT_PROMPT
    knowledge_categories = ("school_overview", "student_handbook")

    def __init__(
        self,
        *,
        duty_prompt: str = "",
        tool_whitelist: tuple[str, ...] | list[str] | None = None,
        model_type: str = "CHAT",
    ) -> None:
        super().__init__(
            agent_key=AGENT_KEY,
            duty_prompt=duty_prompt,
            tool_whitelist=(
                DEFAULT_AGENT_TOOLS[AGENT_KEY] if tool_whitelist is None else tool_whitelist
            ),
            model_type=model_type,
            supported_intents=self.supported_intents,
            display_name=self.display_name,
            knowledge_categories=self.knowledge_categories,
            default_system_prompt=self.default_system_prompt,
        )