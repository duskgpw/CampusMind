"""Task Planning Agent Skill（task_planning，C-AGENT-SIX@1）。

任务规划 Agent：基于课表/考试安排做时间规划与计算，默认白名单
`get_student_schedule`/`get_exam_schedule`/`calculate`/`datetime`。
"""

from app.modules.chat.prompts import SYSTEM_RULES_BLOCK
from app.modules.chat.skills.configurable import ConfigurableToolSkill
from app.modules.chat.tools.registry import DEFAULT_AGENT_TOOLS

_TASK_PLANNING_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Task Planning Agent（时间与任务规划）。职责与规则：
1. 负责把课程、考试与个人日程整理为可执行的学习/复习计划与时间安排。
2. 规划必须基于工具返回的模拟课表、考试安排与当前时间，不得编造课程或考试时间。
3. 输出应含明确的时间段与任务清单；创建日程或任务时只产出草案，须用户确认后执行。
4. 计算类问题用计算工具求值，禁止臆造计算结果。
5. 中文 Markdown 输出。"""

AGENT_KEY = "task_planning"


class TaskPlanningSkill(ConfigurableToolSkill):
    skill_id = AGENT_KEY
    display_name = "任务规划 Agent"
    supported_intents = ("ACADEMIC", "GENERAL")
    default_system_prompt = _TASK_PLANNING_PROMPT
    knowledge_categories = ("academic_affairs", "student_handbook")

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