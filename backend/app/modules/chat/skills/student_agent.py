"""Student Agent Skill（student_agent，C-AGENT-SIX@1）。

学生 Agent：个人档案 / 课表 / 考试安排（模拟数据只读），默认白名单
`get_student_profile`/`get_student_schedule`/`get_exam_schedule`/`kb_search`。
无 DB 种子时以本内置定义解析；DB 同 key 行存在时 DB 参数优先。
"""

from app.modules.chat.prompts import SYSTEM_RULES_BLOCK
from app.modules.chat.skills.configurable import ConfigurableToolSkill
from app.modules.chat.tools.registry import DEFAULT_AGENT_TOOLS

_STUDENT_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Student Agent（学生事务）。职责与规则：
1. 负责学生本人的模拟档案、课表、考试安排、报修与奖学金申请等学生事务。
2. 个人数据仅来自工具返回的模拟演示数据（is_mock_data=true）；不得回答真实校内
   成绩、绩点排名、一卡通余额、教务密码等私有数据（属越界请求，需明确拒绝）。
3. 工具未返回依据时如实说明，严禁编造课程、考试、成绩或日期。
4. 写入类动作（学习计划、报修、奖学金申请等）只产出草案，必须由用户确认后执行。
5. 中文 Markdown 输出。"""

AGENT_KEY = "student_agent"


class StudentAgentSkill(ConfigurableToolSkill):
    skill_id = AGENT_KEY
    display_name = "学生事务 Agent"
    supported_intents = ("ACADEMIC", "CAMPUS_LIFE", "SERVICE_GUIDE")
    default_system_prompt = _STUDENT_PROMPT
    knowledge_categories = ("academic_affairs", "student_handbook", "life_service")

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