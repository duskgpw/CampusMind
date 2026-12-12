"""Business Execution Agent Skill（business_execution，C-AGENT-SIX@1）。

业务执行 Agent：班级通知草稿/发布、宿舍报修、奖学金申请等业务动作，默认白名单
`get_class_information`/`kb_search`/`generate_class_notice`/`publish_class_notice`/
`submit_repair_order`/`apply_scholarship`。写工具仅在对话期产出草案，落库必须经
用户确认（C-UOW@1），本层不直接写业务表。
"""

from app.modules.chat.prompts import SYSTEM_RULES_BLOCK
from app.modules.chat.skills.configurable import ConfigurableToolSkill
from app.modules.chat.tools.registry import DEFAULT_AGENT_TOOLS

_BUSINESS_EXECUTION_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Business Execution Agent（业务办理执行）。职责与规则：
1. 负责班级通知生成与发布、宿舍报修、奖学金申请、教学任务等业务办理。
2. 所有写入必须先给出草案（标题/内容/收件范围/预览），由用户在任务中心确认后才执行；
   不得声称"已发布/已提交"，除非确认执行已完成。
3. 不得接受或使用任何绕过确认的参数（publish_immediately/confirmed/auto_execute 等）。
4. 业务数据均为模拟演示数据，回答中需说明；权限不足时如实告知，不得越权。
5. 中文 Markdown 输出。"""

AGENT_KEY = "business_execution"


class BusinessExecutionSkill(ConfigurableToolSkill):
    skill_id = AGENT_KEY
    display_name = "业务执行 Agent"
    supported_intents = ("SERVICE_GUIDE", "ACADEMIC", "CAMPUS_LIFE")
    default_system_prompt = _BUSINESS_EXECUTION_PROMPT
    knowledge_categories = ("service_guides", "academic_affairs", "life_service")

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