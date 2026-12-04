# module-01 模块开发总结（阶段 3：用户系统与前端基础）

- 审查批次：module-01（CM-INFRA-001/002/003 + CM-CORE-001/002）
- 提交时间：2026-12-04
- 开发平台：华为云码道 CodeArts（主控 + 后端/前端/测试部署 Agent）
- 提交版本：后端 `487f2de`、前端 `fdbd5a4`
- 审查状态：⏳ 待 Antigravity 独立审查（提示词见手册 V1.1 补充.5）

## 一、本批次变更清单

### 后端（487f2de，14 文件）
1. **数据库补齐至 18 表**（CM-INFRA-001 缺口）：新增 `AgentRegistry`/`AgentRunLog` 模型（§3.17/§3.18 全字段）、`0002_agent_registry_and_run_logs.py` 迁移（含 downgrade）、`cli init-system` 五类 Agent 种子（幂等）。
2. **安全底座加固**（CM-INFRA-002）：`verify_password` 捕获 InvalidHashError；deps.py claims 必填/UUID/tid 一致性校验、status≠ACTIVE 即失效。
3. **认证/用户 API 修补**（CM-CORE-001）：
   - **P0 阻断修复**：`users/admin_router.py` 装饰器引用未定义 `router` → 应用无法启动，已改为 `admin_users_router`；
   - 禁用路径补末位管理员保护（400）；
   - 登录统一错误文案（防账号枚举）；
   - `AuditService.log` 可变默认参数修复；
   - `/auth/logout`、`/users/me/password` 补 Envelope response_model。
4. **依赖修复**：`argon2-cryptography`（不存在）→ `argon2-cffi`。

### 前端（fdbd5a4，6 文件）
1. SSE 帧分隔兼容 CRLF/LF；SSEMeta 支持可选 stage/agents、SSEDone 支持可选 agents_involved（向后兼容）。
2. 额度类型对齐后端可空（limit/remaining: number|null）。
3. ProfilePage 额度 null 兼容 + fetchMe catch；AdminUsers/AdminAudit 补 isError 提示；RequireAuth fetchMe catch。

## 二、自测结果（S3-04 实测）

- 后端语法：compileall exit 0；ast 全量校验 102 个 .py 语法错误 0 ✅
- **运行时验证延期（环境阻塞，如实记录）**：pytest（fastapi/pytest 等 14 个依赖缺失 + PyPI 被沙箱拦截 + 无 PG/Redis + Docker daemon 未运行）；前端 tsc/build（node_modules 缺失、网络受限）。
- 详见 `evidence/08-testing-reports/阶段3_模块自测报告.md`。

## 三、审查重点提示（供 Antigravity）

1. `users/admin_router.py` 装饰器修复后各端点权限守卫是否完整；
2. 末位管理员保护的并发边界（两管理员同时降级）；
3. 登录统一文案是否仍有时间侧信道（已做等时哈希校验，请复核）；
4. SSE 可选字段的向后兼容是否破坏既有五帧解析；
5. 18 表模型/迁移与 `docs/database/01_数据库设计.md` §3.17/§3.18 的字段逐一比对。

## 四、验收门槛（module-01）

- [x] 开发完成 + 语法编译通过
- [ ] Antigravity 独立审查（initial-audit-report.md）
- [ ] 修复（fix-record.md）
- [ ] 复测（retest-report.md）
- [ ] 项目负责人验收
- [ ] 运行时验收（待环境具备补测：用户系统 A-01/A-02/A-03）

## 五、审查记录目录

```text
docs/quality-audit/module-01/
├── development-summary.md   ← 本文件
├── initial-audit-report.md  ← 待 Antigravity 产出
├── fix-record.md            ← 待修复后填写
├── retest-report.md         ← 待复测后填写
└── screenshots/
```