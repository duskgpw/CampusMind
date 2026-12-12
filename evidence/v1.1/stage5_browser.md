# 阶段 5 浏览器实测操作清单（供人工截图，`stage5_browser.md`）

- 前端：`http://127.0.0.1:4173`（vite preview，已启动；停止：`Stop-Process -Id <PID> -Force`）
- 后端：`http://127.0.0.1:8000`（campusmind-api，healthy）
- 截图目录：`evidence/v1.1/screenshots/`（本文件为清单，截图为人工补入）
- 账号密码：`student1@ynufe.edu.cn` / `teacher1@ynufe.edu.cn`，密码 `Demo@12345`
- 管理员：`admin@ynufe.edu.cn`（密码需由负责人提供；未提供则跳过 ADMIN 两项，标 BLOCKED）
- 演示数据复位（每轮截图后）：`docker exec -e DATABASE_URL=...campusmind campusmind-api python -m app.cli seed-v11-demo --force`

## 一、截图命名表

| 编号 | 验收项 | 截图文件名 | URL | 账号 |
|---|---|---|---|---|
| S01 | T-01 角色菜单 | `T01-roles-student.png` / `T01-roles-teacher.png` | `/app` | student1 / teacher1 |
| S02 | T-03 个人知识库隔离 | `T03-personal-kb-student-a.png` / `T03-personal-kb-student-b.png` | `/app/personal/knowledge` | student1 / student2 |
| S03 | T-04 跨角色隔离 | `T04-teacher-kb.png` / `T04-student-denied.png` | `/app/personal/knowledge` | teacher1 / student1 |
| S04 | T-05 双域引用角标 | `T05-citation-scope.png` | `/app/chat` | student1 |
| S05 | T-06 记忆与偏好 | `T06-preference-memory.png` | `/app/personal/profile` | student1 |
| S06 | T-11 学习计划确认 | `T11-plan-preview.png` / `T11-plan-confirmed.png` / `T11-task-center.png` | `/app/chat` → `/app/personal/tasks` | student1 |
| S07 | T-12 教师通知发布 | `T12-teacher-notice-draft.png` / `T12-teacher-notice-published.png` | `/app/chat` → `/app/personal/teacher` | teacher1 |
| S08 | T-12 学生收件/已读 | `T12-student-unread.png` / `T12-student-read.png` | `/app/personal/notifications` | student1 |
| S09 | T-14 任务状态追踪 | `T14-task-detail.png` / `T14-cancelled.png` | `/app/personal/tasks` | student1 |
| S10 | 演示台横幅（学生） | `DEMO-badge-student.png` | `/app/personal/student` | student1 |
| S11 | 演示台横幅（教师） | `DEMO-badge-teacher.png` | `/app/personal/teacher` | teacher1 |
| S12 | ADMIN 演示重置 | `ADMIN-demo-reset.png` | `/admin/demo-reset` | admin |
| S13 | ADMIN AI 用量 | `ADMIN-ai-usage.png` | `/admin/ai-usage` | admin |
| S14 | 通知 4 端点（API 证据替代截图） | `T12-api-notifications.json`（可导出） | API | student1 |

## 二、逐项操作步骤与预期

### S01 T-01 角色识别
1. student1 登录 → 侧栏应见「个人工作台」5 项 +「演示台 / 学生演示台」；**不应**见教师演示台。
2. teacher1 登录 → 侧栏应见教师演示台；**不应**见学生演示台。
3. 对话发送「我的课表这周有哪些课」→ 回答基于本人课表；`meta.agents=["student_agent"]`。

### S02 T-03 学生间隔离
1. student1 在 `/app/personal/knowledge` 上传含独有词 `YNUFE_STU_A_SECRET` 的 PDF/MD，状态变为 `ready`。
2. student1 对话检索该词 → 命中并显示「我的知识库」角标。
3. 切 student2 → 同一页面列表为空；对话检索该词 0 命中。

### S03 T-04 教师/学生隔离
1. teacher1 上传《微观经济学教案私有版》含 `TEACHER_ONLY_KEY`。
2. student1 直接访问该文档详情 URL → 404；对话检索 0 命中。
3. ADMIN 访问同一文档 URL（若能取得详情）→ 404（无跨用户读接口）。

### S04 T-05 联合检索角标
1. student1 上传《奖学金自述草稿.md》。
2. 提问：「结合学校国家奖学金官方条件和我的个人自述草稿，帮我对比还缺哪些材料」。
3. 预期：同一条回答含「公共知识库」与「我的知识库」两种引用角标；公共条件与个人内容分列。

### S05 T-06 偏好与未确认记忆
1. `/app/personal/profile` 新增偏好（每日复习 2 小时，避开 22 点后）→ 列表出现。
2. 记忆区新增一条（默认 `is_confirmed=False` 的 AI 推断不可直接创建；用已有演示记忆确认/删除）。
3. 对话「按我的偏好安排今晚复习」→ 计划遵循偏好；删除偏好后再问 → 不再引用。

### S06 T-11 学习计划确认
1. student1 对话：「帮我制定未来 3 天复习计划并写入日程（避开我的课表）」。
2. 预期：出现确认卡片（action_type、标题、预览）；**确认前** `/app/personal/tasks` 仅 1 条 `awaiting_confirmation`，日程无新增。
3. 点击「确认执行」→ toast「已执行」；`/app/personal/schedule` 出现日程；任务中心显示 `completed` 与执行记录、真实日程数。

### S07 T-12 教师通知发布
1. teacher1 对话：「帮我给 2024 级金融 1 班发布一条周三晚停课通知」。
2. 预期：确认卡片显示收件范围（班级/人数）；**确认前** `/app/personal/notifications` 学生侧无新通知。
3. 确认后：学生侧出现 1 条未读；教师台通知列表显示已发布。
4. 重复点击同一确认 → 409 `DUPLICATE_SUBMISSION`（前端提示）。

### S08 T-12 学生通知已读
1. student1 `/app/personal/notifications`（未读过滤开）→ 1 条。
2. 单条已读 → 列表未读数减少；详情 `read_at` 非空。
3. 「全部标为已读」→ toast 显示 `updated_count`；再次点击 → `updated_count` 为 0。

### S09 T-14 任务状态
1. `/app/personal/tasks` 查看上述任务：状态流转 `awaiting_confirmation → running → completed`（或取消路径 `cancelled`）。
2. 详情展示创建时间、执行时间、来源 `AGENT`、工具调用步骤；轨迹超限显示「已截断」横幅。
3. 对非 `awaiting_confirmation` 任务点确认 → 409 `INVALID_TASK_STATE` 提示。

### S10/S11 演示台横幅
1. 学生台/教师台顶部固定显示「虚拟校园演示数据（非正式校务认定）」。
2. 成绩/奖学金区域显示「模拟数据」徽标。
3. 用 ADMIN 打开两个演示台 URL（侧栏「（只读）」入口）→ 页面显示「请使用演示账号登录查看」，**不得**出现 403 请求（浏览器网络面板核验）。

### S12/S13 管理端
1. `/admin/demo-reset` 点击重置 → 二次确认 Dialog → 成功后显示 counts 表与 reset_at；按钮不可重复提交。
2. `/admin/ai-usage` 切换 7/30 天 → totals 卡片与 by_model/by_day 表格加载；空数据显示「—」；错误态可重试。

## 三、判定与归档

- 每张截图保存到 `evidence/v1.1/screenshots/`，文件名严格按上表。
- 每项在 T6 矩阵中填 `PASS / FAIL / BLOCKED`，并附截图路径与操作时间。
- 若某步因数据复位或模型波动无法复现，标注「未复现 + 现象」，不得改判为 PASS。
- ADMIN 密码未提供时，S12/S13 标 BLOCKED，不影响其余项判定。