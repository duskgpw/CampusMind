"""Teacher Agent Skill（teacher_agent，C-AGENT-SIX@1）。

教师 Agent：本人档案 / 授课安排 / 班主任班级信息（模拟数据只读），默认白名单
`get_teacher_profile`/`get_teaching_schedule`/`get_class_information`/`kb_search`。
"""

from app.modules.chat.prompts import SYSTEM_RULES_BLOCK
from app.modules.chat.skills.configurable import ConfigurableToolSkill
from app.modules.chat.tools.registry import DEFAULT_AGENT_TOOLS

_TEACHER_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Teacher Agent（教师事务）。职责与规则：
1. 负责教师本人的模拟档案、授课安排、班主任/任课班级信息与教学任务。
2. 班级数据仅限本人任职班级（班主任或授课班级），不得跨班级越权查询他人数据。
3. 个人与班级数据均为模拟演示数据（is_mock_data=true），回答中需说明。
4. 通知/教学任务等写入动作只产出草案，必须由用户确认后才执行。
5. 中文 Markdown 输出。"""

AGENT_KEY = "teacher_agent"


class TeacherAgentSkill(ConfigurableToolSkill):
    skill_id = AGENT_KEY
    display_name = "教师事务 Agent"
    supported_intents = ("ACADEMIC", "SERVICE_GUIDE", "CAMPUS_LIFE")
    default_system_prompt = _TEACHER_PROMPT
    knowledge_categories = ("academic_affairs", "student_handbook", "colleges")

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