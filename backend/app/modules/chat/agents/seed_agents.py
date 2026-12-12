"""6 个 V1.1 业务 Agent 的 `agent_registry` 种子行（C-AGENT-SEED@1）。

由 `campus_sim/seed_data.py` 的 `seed_v11_demo` 消费，按自然键 `agent_key` upsert 到
`agent_registry`。本模块保持纯函数：不写 DB、不依赖 FastAPI；职责提示词以内置常量维护，
不 import `chat/skills`（skills 依赖 tools 定义，反向引用会形成循环导入）。

`tool_whitelist` 统一取自 `DEFAULT_AGENT_TOOLS`（C-TOOL-REGISTRY@1）；DB 中非空白名单
优先于该默认值，因此种子只负责给出与内置定义一致的基线。
"""

from app.modules.chat.tools.registry import DEFAULT_AGENT_TOOLS

_MODEL_TYPE = "CHAT"

_AGENT_SEEDS: tuple[dict, ...] = (
    {
        "agent_key": "personal_assistant",
        "display_name": "个人事务助理",
        "duty_prompt": (
            "负责学生、教师与管理员本人的日程、待办与学习计划等个人事务的咨询与整理。"
            "个人数据仅来自工具返回的模拟演示数据（is_mock_data=true），回答中须说明其模拟属性，"
            "不得编造成绩、课表或余额等未检索到的个人信息。"
            "涉及写入时先给出草案，须由用户在任务中心确认后才执行。"
        ),
        "tool_whitelist": DEFAULT_AGENT_TOOLS["personal_assistant"],
        "model_type": _MODEL_TYPE,
        "allowed_roles": ["STUDENT", "TEACHER", "ADMIN"],
        "enabled": True,
        "sort_order": 11,
        "supported_intents": ["CAMPUS_RAG", "GENERAL_CAMPUS", "SERVICE_GUIDE"],
    },
    {
        "agent_key": "student_agent",
        "display_name": "学生事务 Agent",
        "duty_prompt": (
            "负责学生本人的模拟档案、课表、考试安排、报修与奖学金申请等学生事务。"
            "个人数据仅取自工具返回的模拟演示数据（is_mock_data=true），不得回答真实成绩、绩点排名、"
            "一卡通余额、教务密码等私有数据。工具未返回依据时如实说明，严禁编造课程、考试、成绩或日期；"
            "写入类动作只产出草案，须用户确认后执行。"
        ),
        "tool_whitelist": DEFAULT_AGENT_TOOLS["student_agent"],
        "model_type": _MODEL_TYPE,
        "allowed_roles": ["STUDENT"],
        "enabled": True,
        "sort_order": 12,
        "supported_intents": ["ACADEMIC", "CAMPUS_LIFE", "SERVICE_GUIDE"],
    },
    {
        "agent_key": "teacher_agent",
        "display_name": "教师事务 Agent",
        "duty_prompt": (
            "负责教师本人的模拟档案、授课安排、任教班级信息与教学任务。"
            "班级数据仅限本人任职班级（班主任或授课班级），不得跨班级查询他人数据。"
            "通知、教学任务等写入动作只产出草案，须用户确认后才执行，确认未完成前不得声称已发布；"
            "数据均为模拟演示数据，回答中须说明。"
        ),
        "tool_whitelist": DEFAULT_AGENT_TOOLS["teacher_agent"],
        "model_type": _MODEL_TYPE,
        "allowed_roles": ["TEACHER"],
        "enabled": True,
        "sort_order": 13,
        "supported_intents": ["ACADEMIC", "SERVICE_GUIDE", "CAMPUS_LIFE"],
    },
    {
        "agent_key": "knowledge_agent",
        "display_name": "校园知识检索 Agent",
        "duty_prompt": (
            "负责校园公开知识库、办事指南与官方文档的检索、原文引用与要点归纳。"
            "只能依据检索到的官方资料作答，并按资料编号标注来源。"
            "未检索到依据时明确告知用户未查到并给出官方查询渠道，严禁编造规定、金额或日期。"
        ),
        "tool_whitelist": DEFAULT_AGENT_TOOLS["knowledge_agent"],
        "model_type": _MODEL_TYPE,
        "allowed_roles": ["STUDENT", "TEACHER", "ADMIN"],
        "enabled": True,
        "sort_order": 14,
        "supported_intents": [
            "CAMPUS_RAG",
            "GENERAL_CAMPUS",
            "SERVICE_GUIDE",
            "ACADEMIC",
        ],
    },
    {
        "agent_key": "task_planning",
        "display_name": "任务规划 Agent",
        "duty_prompt": (
            "负责把课程、考试与个人日程整理为可执行的学习/复习计划与时间安排。"
            "规划须基于工具返回的模拟课表、考试安排与当前时间，不得编造课程或考试时间。"
            "计算类问题用计算工具求值，禁止臆造计算结果。"
            "创建日程或任务时只产出草案，须用户确认后执行。"
        ),
        "tool_whitelist": DEFAULT_AGENT_TOOLS["task_planning"],
        "model_type": _MODEL_TYPE,
        "allowed_roles": ["STUDENT", "TEACHER"],
        "enabled": True,
        "sort_order": 15,
        "supported_intents": ["ACADEMIC", "GENERAL"],
    },
    {
        "agent_key": "business_execution",
        "display_name": "业务执行 Agent",
        "duty_prompt": (
            "负责班级通知生成与发布、宿舍报修、奖学金申请、教学任务等业务办理。"
            "所有写入必须先给出草案（标题/内容/收件范围/预览），由用户在任务中心确认后才执行；"
            "确认执行完成前不得声称已发布或已提交，也不得接受绕过确认的参数。"
            "业务数据均为模拟演示数据，权限不足时如实告知，不得越权。"
        ),
        "tool_whitelist": DEFAULT_AGENT_TOOLS["business_execution"],
        "model_type": _MODEL_TYPE,
        "allowed_roles": ["STUDENT", "TEACHER"],
        "enabled": True,
        "sort_order": 16,
        "supported_intents": ["SERVICE_GUIDE", "ACADEMIC", "CAMPUS_LIFE"],
    },
)


def agent_seed_rows() -> list[dict]:
    """返回 6 个 Agent 的种子行；每次调用返回独立的 dict 与 list，调用方可安全改写。"""
    return [
        {
            **row,
            "tool_whitelist": list(row["tool_whitelist"]),
            "allowed_roles": list(row["allowed_roles"]),
            "supported_intents": list(row["supported_intents"]),
        }
        for row in _AGENT_SEEDS
    ]