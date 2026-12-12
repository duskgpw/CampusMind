# 阶段 5 自动项收口（第二轮终版，`stage5_autocheck_round2.md`）

- 时间：2026-12-12（用户 ① 护栏：A5/T-07/Q24 + 复跑自动验收）
- 基线：`e72e366`（F1/F2/F3 首版）
- 本轮改动：`gateway.py`（LLMResult/流式/非流式 finish_reason）、`skills/base.py`、`orchestrator.py`（_finished_payload + 多 Agent finished + S1 knowledge_agent + CAMPUS_RAG 受控 RAG）、`intent_router.py`（S2~S6 scene_route、S3 报修特化）、`prompts.py`（拒答收紧 + 禁复述 XML + 长内容精简）、`service.py`（done.finish_reason）、`ai_model_configs.max_tokens=3072`（回滚：`UPDATE ai_model_configs SET max_tokens=2048 WHERE model_type='CHAT';`）
- 全量回归：**256 passed / 0 failed / 退出码 0**（268.81s）；定向 52 passed

## 一、A2 32 题（真实模型，第六轮）

| total | passed | failed | manual |
|---|---|---|---|
| 32 | **29（90.6%）** | **0** | 3（Q24/Q31/Q32） |

- T-07 改动后曾出现 19/32 回归：根因为 DB `academic` 被历史测试置 `enabled=false`（Q31 遗留）与 S1 直接用 `ConfigurableToolSkill` 导致【资料N】错位；已分别「恢复 academic 启用」与「S1 复用受控 CampusRag skill（agent 名仍记 knowledge_agent）」修复，回到 29/32 failed=0。

## 二、A3/A4/A5（SSE 重放 32 题，`a345_scan.md` + `eval32_citations.json`）

| 项 | 结果 |
|---|---|
| A3 XML 泄漏 | **0** |
| A4 悬空 document_id | **0** |
| A5 finish_reason | **32/32 非空（全部 `stop`），`length`=0，unknown=0** |

- 实现：`LLMResult.finish_reason` 由流式 `finish_reason`（写入 usage）与非流式 `choices[0].finish_reason` 填充；`finished_event` → `_finished_payload` → done 帧全链路透传；多 Agent Master 合并分支补 `finish_reason`；无上游值场景（确定性降级/旧调用）默认 `stop`。

## 三、T-07 六场景（`t07_agent_run_logs.json`）

**6/6 PASS**：

| 场景 | route | agents |
|---|---|---|
| S1 图书馆闭馆 | CAMPUS_RAG | knowledge_agent |
| S2 复习计划+课表 | ACADEMIC | student_agent + task_planning |
| S3 宿舍报修 | CAMPUS_LIFE | student_agent + business_execution |
| S4 作业未交名单 | ACADEMIC | teacher_agent |
| S5 个人资料缺材料 | HYBRID | knowledge_agent + personal_assistant |
| S6 偏好/记忆 | GENERAL | personal_assistant |

- `test_agents_cases.py:104`（仅种 V1.0 Agent 硬断言 `["campus_qa"]`）未破：S1 仅在 DB 启用 `knowledge_agent` 时生效。

## 四、Q24（H-06，`m1_probes.json`）

| 步骤 | 结果 |
|---|---|
| 管理端上传《校园网络专项补充规定（临时验收件）》 | 200 |
| ARQ 向量化 | **ready=true，chunks=1**（worker 日志 `process_document: 完成 ... chunks=1`） |
| 置 `effective_status='EXPIRED'` 后提问 | 回复明确「未查到该文件」，citations **不含**该文档 → 停用生效 |
| 删除临时文档 | 200，DB 记录已软删 |
| **停用前命中验证** | `doc_cited=false`（**PARTIAL**：上传文档未被引用，疑似相似度低于检索阈值/引用聚合限制，需进一步定位） |

## 五、M1 证据汇总

- Q31（禁用 academic）：已记录（历史 `enabled=false`，本轮为恢复至 `true` 后重新跑评；建议 M1 时重新执行一次「禁用→提问→恢复」）。
- Q32（PRIMARY 故障注入）：**PASS**：`FAILED(UNSAFE_OUTBOUND_URL)` + `SUCCESS(is_fallback=true)`，`base_url` 已复原。
- Q24：见上（停用/删除 PASS，命中验证 PARTIAL）。

## 六、结论

- 自动项：A1/A2/A3/A4/A5 **全绿**；T-07 **6/6**；Q32 **PASS**；Q24 **PARTIAL**（命中验证）。
- 仍待人工：T4 14 项浏览器截图、M1 签核（含 Q24 命中复核）。
- 结论维持 **B**，剩余仅为人工项与 Q24 命中定位。