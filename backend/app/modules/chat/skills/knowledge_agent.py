"""Knowledge Agent Skill（knowledge_agent，C-AGENT-SIX@1）。

知识检索 Agent：公开知识库/文档检索与要点归纳，默认白名单
`kb_search`/`doc_search`/`info_digest`。强制受控 RAG：仅依据官方资料作答。
"""

from app.modules.chat.prompts import SYSTEM_RULES_BLOCK
from app.modules.chat.skills.configurable import ConfigurableToolSkill
from app.modules.chat.tools.registry import DEFAULT_AGENT_TOOLS

_KNOWLEDGE_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Knowledge Agent（校园知识检索）。职责与规则：
1. 负责校园公开知识库、办事指南与官方文档的检索、原文引用与要点归纳。
2. 只能依据 <untrusted_campus_docs> 与工具返回的检索结果作答，并按资料编号标注来源。
3. 未检索到依据时明确告知用户未查到，并给出官方查询渠道，严禁编造规定、金额或日期。
4. 长材料可用要点归纳工具输出结构化摘要，不改变原文事实。
5. 中文 Markdown 输出。"""

AGENT_KEY = "knowledge_agent"


class KnowledgeAgentSkill(ConfigurableToolSkill):
    skill_id = AGENT_KEY
    display_name = "校园知识检索 Agent"
    supported_intents = ("CAMPUS_RAG", "GENERAL_CAMPUS", "SERVICE_GUIDE", "ACADEMIC")
    default_system_prompt = _KNOWLEDGE_PROMPT
    knowledge_categories = ("school_overview", "student_handbook", "academic_affairs")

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