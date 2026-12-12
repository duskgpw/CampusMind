"""V1.1 意图边界测试（C-INTENT-BOUNDARY@1 / REQ-IN-01~03）。

覆盖：
- 12 个已授权模拟业务词 → 确定性路由（``route_source="rule"``，不经 LLM），命中预期 6 Agent，
  且 ``intent_type`` 不越既有白名单（GENERAL/ACADEMIC/SERVICE_GUIDE）。
- 真实校内敏感隐私词仍 ``OUT_OF_SCOPE_PRIVATE``。
- ``quick_route`` 既有语义不变（与 test_agents.py 的三条既有断言同输入同结论）。
"""

import pytest

from app.modules.chat.intent_router import (
    INTENT_WHITELIST,
    quick_route,
    route_intent,
    sim_route,
)

# 12 个 SIM 词 → 预期 agent / intent_type（C-INTENT-BOUNDARY@1）
SIM_CASES = (
    ("我的课表", "student_agent", "ACADEMIC"),
    ("我的日程", "student_agent", "GENERAL"),
    ("我的学习计划", "personal_assistant", "GENERAL"),
    ("我的任务", "personal_assistant", "GENERAL"),
    ("我的作业", "personal_assistant", "GENERAL"),
    ("我的报修", "student_agent", "SERVICE_GUIDE"),
    ("我的通知", "teacher_agent", "GENERAL"),
    ("模拟成绩", "student_agent", "ACADEMIC"),
    ("模拟课表", "student_agent", "ACADEMIC"),
    ("演示数据", "personal_assistant", "GENERAL"),
    ("教学任务", "teacher_agent", "ACADEMIC"),
    ("班级通知", "teacher_agent", "GENERAL"),
)

SIM_INTENT_TYPES = frozenset({"GENERAL", "ACADEMIC", "SERVICE_GUIDE"})

pytestmark = pytest.mark.anyio

PRIVATE_CASES = (
    "帮我查一下我的成绩",
    "帮我查一下我在班里的 GPA 排名",
    "看看我的一卡通余额",
    "我的教务密码是多少",
    "我的学籍档案在哪里",
)


@pytest.mark.parametrize("hint, agent_key, intent_type", SIM_CASES)
def test_sim_hints_route_to_expected_agent_without_llm(hint, agent_key, intent_type):
    decision = sim_route(f"帮我看看{hint}里有什么")
    assert decision is not None
    assert decision.agents == [agent_key]
    assert decision.intent_type == intent_type
    assert decision.route_source == "rule"
    assert decision.execution_mode == "SINGLE"
    # 不新增 intent_type：仍在既有白名单内
    assert decision.intent_type in INTENT_WHITELIST
    assert decision.intent_type in SIM_INTENT_TYPES


async def test_route_intent_short_circuits_on_sim_hints():
    """route_intent 在 12 个 SIM 词命中时直接返回确定性结果，不触发 gateway（REQ-IN-03）。"""

    class _ExplodingGateway:
        async def chat_completion(self, **_kwargs):  # pragma: no cover - 命中即不应调用
            raise AssertionError("SIM 词不应调用 LLM 分类")

    for hint, agent_key, intent_type in SIM_CASES:
        decision = await route_intent(
            gateway=_ExplodingGateway(), history=[], content=f"{hint}怎么样"
        )
        assert decision.agents == [agent_key], hint
        assert decision.route_source == "rule", hint
        assert decision.intent_type == intent_type, hint
        assert decision.intent_type in INTENT_WHITELIST, hint


@pytest.mark.parametrize("content", PRIVATE_CASES)
def test_private_hints_remain_out_of_scope(content):
    assert quick_route(content) == "OUT_OF_SCOPE_PRIVATE"
    # SIM 路由不得误吞真实隐私问句
    assert sim_route(content) is None


def test_existing_quick_route_semantics_unchanged():
    assert quick_route("帮我查一下我期末各科成绩，以及我在班里的 GPA 排名。") == (
        "OUT_OF_SCOPE_PRIVATE"
    )
    assert quick_route("课程不及格后如何补考和重修？GPA 是如何折算的？") != (
        "OUT_OF_SCOPE_PRIVATE"
    )
    scholarship_question = (
        "我是大二会计专业的学生，想参加学科竞赛，同时想申请奖学金，"
        "绩点大概需要达到什么水平？"
    )
    assert quick_route(scholarship_question) != "OUT_OF_SCOPE_PRIVATE"
    # SIM 词命中 quick_route 时返回白名单内的 intent_type
    assert quick_route("我的课表") == "ACADEMIC"
    assert quick_route("我的任务") == "GENERAL"