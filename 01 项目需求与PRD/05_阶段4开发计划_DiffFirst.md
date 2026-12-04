# 阶段 4 校园业务模块开发计划（Diff-First，先审后干）

- 编制：主控 Agent（架构师角色）｜提报对象：项目负责人 → 技术战略顾问审查
- 依据：CM-DIR-001 §3.5；冻结契约 `agent-workspace/api-contract.md`、`documentation/API_SPECIFICATION.md` §5/§6/§7.3、`documentation/DATABASE_DESIGN.md` §3.9~§3.12
- 方法：**Diff-First**——以冻结契约逐项对照现有预研实现，先出差异与变更清单，审查通过后才开展大规模改码
- 门禁：审查通过前不进入阶段 4 编码；阶段 4 完成后作为 `module-02` 走 V1.1 七步独立审查

---

## 一、范围（CM-BIZ-001~004）

| 任务 | 范围 | 现有预研基线 |
|---|---|---|
| CM-BIZ-001 | 通知公告 / FAQ / 办事指南后端（角色边界、上下架、审计） | 已存在 `modules/{notices,guides}`（阶段 4/5 顺带修改 5 文件中 4 个属此域） |
| CM-BIZ-002 | 校园服务请求后端（`SR-YYYYMMDD-XXXX`、可见性、指派、状态机） | 已存在 `modules/tickets`（本次工作区未修改） |
| CM-BIZ-003 | 师生工作台前端（Dashboard/通知/FAQ指南/服务请求） | 已存在 `frontend/src/pages/workspace/*`（阶段 3 已验收底座） |
| CM-BIZ-004 | 管理后台业务治理前端（通知/FAQ/指南/工单指派） | 已存在 `frontend/src/pages/admin/*` 对应页面 |

## 二、契约 vs 现有实现差异清单（Diff-First 核心）

### 2.1 CM-BIZ-001 通知/FAQ/指南
| # | 契约要求（冻结） | 现有实现 | 差异/动作 |
|---|---|---|---|
| D-01 | `POST /notices` 请求 `title/content/category/expires_at`，category 必填语义以 API_SPEC §5.1 为准 | 工作区修改：`category` 增加默认 `"综合通知"` | **RFC 议题 1**：请求字段必填→可选是否属冻结契约变更（结论见 §五） |
| D-02 | `POST /admin/faqs` category 必填（§7.3） | 修改：默认 `"常见问题"`；`GuideCreate.category/target_roles` 默认值 | **RFC 议题 1**（同上） |
| D-03 | 事务边界（api-contract 约定：router 不 commit，service flush，get_db 收口） | 修改：faq/guide/notice 写操作 service 内 `commit` | **RFC 议题 2**：事务提交时点变更需评审（影响审计原子性表述） |
| D-04 | 通知/FAQ/指南响应字段与 §5.1/§5.2 一致（含 author_name、置顶、状态） | 已实现 | 复核即可 |
| D-05 | 上架/下架/删除审计动作 | 已实现（NOTICE_/FAQ_/GUIDE_*） | 复核即可 |

### 2.2 CM-BIZ-002 服务请求
| # | 契约要求 | 现有实现 | 差异/动作 |
|---|---|---|---|
| D-06 | `SR-YYYYMMDD-XXXX`、唯一约束、并发重试 | 已实现（Redis INCR + 唯一索引重试） | 复核 |
| D-07 | `/process` 终态与 `resolution_note` 必填 | 已实现 | 复核 |
| D-08 | `/assign` 仅 ACTIVE TEACHER/ADMIN、PENDING→IN_PROGRESS | 已实现 | 复核 |
| D-09 | 可见性 requester/assignee/ADMIN | 已实现 | 复核 |

### 2.3 CM-BIZ-003/004 前端
| # | 契约要求 | 现有实现 | 差异/动作 |
|---|---|---|---|
| D-10 | 通知/FAQ/指南/请求页面接入真实 API，无 mock | 已有 | 复核 |
| D-11 | 管理页 CRUD、指派、处理抽屉 | 已有 | 复核 |

## 三、并行开发计划（审查通过后执行）

| 阶段 | Agent | 任务 | 文件所有权 | 依赖 |
|---|---|---|---|---|
| 4-A | 后端 Agent | CM-BIZ-001 契约复核 + RFC 议题落地（notices/guides） | `backend/app/modules/{notices,guides}/**` | 本计划通过 + RFC 议题裁决 |
| 4-B | 后端 Agent | CM-BIZ-002 契约复核 + 缺口修补（tickets） | `backend/app/modules/tickets/**` | CM-BIZ-001 契约冻结（并行可） |
| 4-C | 前端 Agent | CM-BIZ-003/004 页面契约复核 + 缺口修补 | `frontend/src/pages/{workspace,admin}/**`、`frontend/src/api/{notices,guides,tickets,adminContent,adminTickets}.ts` | 后端契约接口确认 |
| 4-D | 测试部署 Agent | 接口/权限/闭环测试扩充（pytest）+ 容器实跑 | `backend/tests/**`、`evidence/08-testing-reports/` | 4-A/4-B/4-C 完成 |

**并行度**：4-A/4-B/4-C 可同时启动（写集互斥）；4-D 在三者完成后执行。预计 1~1.5 个工作日（预研复用）。

## 四、验收标准（阶段 4）

1. 手册 §8 校园业务验收项：通知/FAQ/指南/服务请求冒烟通过；
2. `pytest` 相关用例全绿（新增/扩充电试用例）；
3. 权限边界：学生发布 403、教师改他人 403、越权工单 403、指派流转闭环；
4. `module-02` 独立审查通过（Antigravity 复测）。

## 五、批次 B 隔离修改的裁决建议（RFC 预提）

1. **RFC-001（字段默认值放宽）**：`notices.category`、`faqs.category`、`guides.category/target_roles` 由"必填无默认"改为"带默认值"。建议**批准**——仅放宽请求校验，字段名/响应结构不变，向后兼容；批准后作为阶段 4 正式变更入 `api-contract.md` 变更记录。
2. **RFC-002（事务提交时点）**：服务层写操作由 `flush` 改为 `commit`。建议**批准并统一规范**——需在 `api-contract.md` 事务矩阵中明确"业务写操作由 service 显式 commit，get_db 收口改为幂等容错"，并全模块对齐（避免部分模块 flush、部分 commit 的不一致）。
3. 待顾问确认后，将两份 RFC 落文并更新契约版本（C-AUDIT-DB@1 v1.1）。

## 六、风险与缓解

| 风险 | 缓解 |
|---|---|
| 批次 B 修改混入阶段 3 复测边界 | 已隔离未提交；阶段 4 专属 commit 携带 |
| 字段默认值放宽掩盖客户端未传参问题 | 前端表单仍保持必填校验；后端默认值仅兜底 |
| 事务语义不统一 | RFC-002 统一全模块事务规范后，加一致性测试 |
## 七、CM-DIR-002 修订记录（2026-12-05，计划获批准）

1. **RFC-001 / RFC-002 已获项目负责人批准并落地**（登记于 `agent-workspace/api-contract.md`「已批准变更记录」）；
2. **S2-P2-01（模型 `base_url` SSRF 校验）划归阶段 5 AI 核心 Agent**（`CM-AI-001`，提交审查前必须完成协议与内网/元数据地址拦截）；
3. **`backend/app/modules/knowledge/service.py` 继续隔离，留待阶段 5 提交**，严禁混入阶段 4 Commit；
4. **新增 `NEW-P2-01` 修复任务**：`frontend/src/components/ui/toast.tsx` 状态引用更新（2 行补丁），并入 S4-03 首批前端提交，在阶段 4 复测中验证 Toast 弹窗；
5. **新增并行任务**：`campus-data/README.md` 云南财经大学公开种子语料台账（≥15 份，仅公开资料），为阶段 5 RAG 铺路；
6. **M01-P1-04 残余 P2（`TRUSTED_PROXY_IPS`）**：列入阶段 4/7 安全加固跟踪（不阻塞）；
7. 阶段 4 实跑一律基于**纯净已提交 Commit**（吸取 `NEW-OBS-01` 测试口径教训）；领导 baseline（初轮 `49 passed, 6 failed`）中阶段 4 相关 5 个失败用例须在阶段 4 后全部转绿。