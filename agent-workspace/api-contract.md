# API 接口契约（api-contract.md · 冻结版）

- 状态：✅ **已冻结（2026-12-04，阶段 2 · S2-04 完成）**
- 生效范围：阶段 3 起前后端/AI 核心并行开发以本契约为唯一依据；禁止自行定义或修改接口。
- **权威文件（完整字段定义）**：
  1. `documentation/API_SPECIFICATION.md` §1~§7（基线冻结）
  2. `docs/API/01_API接口规范.md` §8（Agent 管理增补冻结）
- 数据库契约：`documentation/DATABASE_DESIGN.md` + `docs/database/01_数据库设计.md`（18 表）

## 核心约定速查
- 包络：`{code, message, data, request_id}`；错误码表见基线 §1.3。
- 鉴权：`Authorization: Bearer <JWT>`；401/403 语义见基线。
- 分页：`PageData{items,total,page,page_size}`。
- SSE（`POST /api/v1/conversations/{id}/messages`，stream=true）：五帧 `meta → citations(如有) → delta* → done|error`；stream=false 返回包络 `{user_message, assistant_message, remaining_quota}`。
- Agent 管理：前缀 `/api/v1/admin/agents`（ADMIN）；内置五类不可删除、master 不可禁用；执行日志只读。
- SSE 新增可选字段（向后兼容）：meta.stage / meta.agents；done.agents_involved。

## 变更流程
任何字段/端点增删 → RFC 变更单（编号 RFC-YYYYMMDD-XXX）→ 主控评审 → 项目负责人批准 → 更新本文件与权威文件 → 通知全部开发 Agent。未经批准擅自变更接口的代码一律退回。