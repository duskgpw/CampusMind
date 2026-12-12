# 阶段 5 浏览器实测操作清单与全流程归档（`stage5_browser.md`）

- 前端：`http://127.0.0.1:4173`（vite preview）
- 后端：`http://127.0.0.1:8000`（campusmind-api，healthy）
- 截图目录：`evidence/v1.1/screenshots/`（22 张 `.png` + 1 份 `.json` 已全部实测归档）
- 账号：`student1@ynufe.edu.cn` / `student2@ynufe.edu.cn` / `teacher1@ynufe.edu.cn` / `admin@ynufe.edu.cn`
- 收尾复位：已完成 `S12 /admin/demo-reset` 重建及 `psql` 复原 `STUDENT.daily_request_limit = 30`、确认 `agent_registry` 全部 `11` 个 Agent `enabled = t`

## 一、截图命名表与实测判定

| 编号 | 验收项 | 截图文件名 | URL | 账号 | 实测判定 |
|---|---|---|---|---|---|
| S01 | T-01 角色菜单 | `T01-roles-student.png` / `T01-roles-teacher.png` | `/app` | student1 / teacher1 | **PASS** |
| S02 | T-03 个人知识库隔离 | `T03-personal-kb-student-a.png` / `T03-personal-kb-student-b.png` | `/app/personal/knowledge` | student1 / student2 | **PASS** |
| S03 | T-04 跨角色隔离 | `T04-teacher-kb.png` / `T04-student-denied.png` | `/app/personal/knowledge` | teacher1 / student1 | **PASS** |
| S04 | T-05 双域引用角标 | `T05-citation-scope.png` | `/app/chat` | student1 | **PASS（二轮修复后重测）** |
| S05 | T-06 记忆与偏好 | `T06-preference-memory.png` / `T06-preference-chat.png` | `/app/personal/profile` → `/app/chat` | student1 | **PASS（二轮修复后重测）** |
| S06 | T-11 学习计划确认 | `T11-plan-preview.png` / `T11-plan-confirmed.png` / `T11-task-center.png` | `/app/chat` → `/app/personal/schedule` → `/app/personal/tasks` | student1 | **PASS（二轮修复后重测）** |
| S07 | T-12 教师通知发布 | `T12-teacher-notice-draft.png` / `T12-teacher-notice-published.png` | `/app/chat` → `/app/personal/teacher` | teacher1 | **PASS（二轮修复后重测）** |
| S08 | T-12 学生收件/已读 | `T12-student-unread.png` / `T12-student-read.png` | `/app/personal/notifications` | student1 | **PASS** |
| S09 | T-14 任务状态追踪 | `T14-task-detail.png` / `T14-cancelled.png` | `/app/personal/tasks` | student1 | **PASS** |
| S10 | 演示台横幅（学生） | `DEMO-badge-student.png` | `/app/personal/student` | student1 / admin | **PASS** |
| S11 | 演示台横幅（教师） | `DEMO-badge-teacher.png` | `/app/personal/teacher` | teacher1 / admin | **PASS** |
| S12 | ADMIN 演示重置 | `ADMIN-demo-reset.png` | `/admin/demo-reset` | admin | **PASS** |
| S13 | ADMIN AI 用量 | `ADMIN-ai-usage.png` | `/admin/ai-usage` | admin | **PASS** |
| S14 | 通知 4 端点（API 证据替代截图） | `T12-api-notifications.json` | API | student1 / student2 | **PASS** |

**总计**：**14 / 14 PASS**

## 二、核心复测详情（二轮融合修复后实测）

1. **S04（T-05 双域联合检索与角标，PASS）**：
   - `student1` 在 `/app/chat` 发送「结合学校国家奖学金官方条件和我的个人自述草稿，帮我对比还缺哪些材料」，路由 `HYBRID`（`knowledge_agent, personal_assistant`）。
   - `citations` 返回 3 条：#1《奖学金自述草稿》（`scope="PERSONAL"`，UI 渲染 `我的知识库` 角标）、#2《电子版学生手册（本科生）2026年》（`scope="PUBLIC"`，UI 渲染 `公共知识库` 角标）、#3《个人高数错题笔记》（`scope="PERSONAL"`）。
   - 回复正文对照草稿与官方条件，准确指出尚缺班主任/辅导员推荐信与纸质盖章审批表。
2. **S05（T-06 偏好与受控记忆注入，PASS）**：
   - `/app/personal/profile` 已启用 `STUDY/daily_review = 每日复习2小时，避开22点后`；在 `/app/chat` 提问「我想制定复习计划，请先参考我设置的学习偏好给出建议」，`personal_assistant` 显式回显「你启用的学习偏好我已读取并会遵循：每日复习 2 小时，且避开 22:00 之后」，并结合当前时间 `22:46` 建议今晚不排、明日起 `19:30–21:30` 执行。
3. **S06（T-11 学习计划对话草案 → 确认写入日程 → 任务中心，PASS）**：
   - 提问「帮我制定未来 3 天复习计划并写入日程（避开我的课表）」，路由 `["student_agent", "task_planning", "business_execution"]`（`SEQUENTIAL`），依次读取 `get_student_schedule`、`get_exam_schedule`、`datetime`，最终调用 `create_study_plan` 弹出确认卡片（`task_id=4edd2990-...`）。
   - 确认前验证 `/api/v1/personal/schedules` 保持 `2` 条不变；点击「确认执行」返回 `200 OK`、`schedule_count=3`，`/app/personal/schedule` 实增 3 条不冲突复习时段（共 `5` 条），`/app/personal/tasks` 与执行记录同步更新为 `completed`（22 ms）。
4. **S07（T-12 教师通知多步对话草案 → 确认发布 → 教师/学生闭环，PASS）**：
   - `teacher1` 提问「帮我给计算机科学与技术2024级1班发布一条周三晚停课通知」，路由 `business_execution`，同一轮次内先后调用 `get_class_information`（ok）→ `publish_class_notice`（`pending_confirmation`），生成草案并弹出确认卡片（注明「尚未发布」「共 3 名学生」）。
   - 点击「确认执行」返回 `200 OK`（`notification_id=9f8dfb12-...`, `recipient_count=3`）；`/app/personal/teacher`「已发布通知」展示该通知；API 复查 `student1` 未读通知实时到账 1 条。

## 三、首轮已通过项汇总

- **S01 / S10 / S11**：三角色菜单、学生/教师演示台「虚拟校园演示数据（非正式校务认定）」横幅及「模拟数据」徽标完整；ADMIN 打开两个演示页显示「请使用演示账号登录查看」且 `0` 个 `403`。
- **S02 / S03**：学生间/师生间知识库隔离与跨角色 API `404 NOT_FOUND`、对话 `OUT_OF_SCOPE_PRIVATE` 0 命中实测通过。
- **S08 / S09 / S14**：学生未读过滤、单条标已读（`read_at` 更新）、`read-all` 幂等（`student2` 首调 `1` / 次调 `0`）、任务详情与取消路径全部通过。
- **S12 / S13**：`/admin/demo-reset`（Dialog 二次确认 + 13 类计数 + `reset_at`）与 `/admin/ai-usage`（7/30 天切换）全部通过。

## 四、附带保留的存量/体验观察项（非本阶段阻断）

- V1.0 存量端点 `PUT /api/v1/admin/quota-policies` 提交更新后在返回序列化 `QuotaPolicyOut.updated_at` 时报错 `500 MissingGreenlet`。
- 前端对话页用户发送消息存在短时双气泡与 `tool_call` start/end 各自渲染为一条进度项的视觉细节。
