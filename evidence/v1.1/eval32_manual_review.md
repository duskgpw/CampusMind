# 阶段 5 M1 人工核验记录（`eval32_manual_review.md`）

- 核验时间：2026-12-12
- 核验基线：`fc36dae`
- 运行环境：`http://127.0.0.1:8000`（`campusmind-api` / `campusmind-worker` healthy，宿主机 TLS bridge 连通模型上游）
- 核验范围：A2 32 题中的 3 项人工复核项（**Q24 / Q31 / Q32**）

## 一、汇总结论

| 题号 | 对应验收项 | 结果 | 关键证据 |
|---|---|---|---|
| **Q24** | H-06 临时文档上传 → 向量化命中 → 置 `EXPIRED` 停用过滤 → 删除清理 | **PASS** | 上传并向量化 `READY`（`chunks=1`）；停用前真实提问命中该临时规定并引用（含 `9876MB` 条款）；置 `EXPIRED` 后同问题不再引用且回答「未查到」；删除 `200` 清理完成 |
| **Q31** | E-06 禁用业务 Agent 后降级处理（无崩溃、无幻觉）并恢复 | **PASS** | 通过 `POST /api/v1/admin/agents/{id}/toggle` 实测禁用 `academic` → 提问「选课和学分有什么规定？」降级为 `general`（`citations_count=0`，无报错/未虚构引用）→ 复原 `enabled=true` |
| **Q32** | C-02 / H-07 主模型故障注入触发异构/备用模型兜底并恢复 | **PASS** | `evidence/v1.1/m1_probes.json` 实证：注入非法 `PRIMARY base_url` 触发 `FAILED (UNSAFE_OUTBOUND_URL)`，随后 `is_fallback=true` 调用 `deepseek-chat` `SUCCESS`，`base_url` 已复原 |

**M1 总评**：**3 / 3 PASS**

---

## 二、逐题核验明细

### 1. Q24（H-06 知识文档生命周期与 EXPIRED 过滤）
- **背景复核**：上一轮自动脚本（`m1_probes.json`）在停用前出现了 `doc_cited=false`，原因在于短测试文本与长题干相似度/聚合排名竞争，未能定位停用前的正命中闭环。
- **本轮独立实测（`scripts/stage5_q24_probe.py` 口径）**：
  1. 管理端上传临时测试文件《云南财经大学校园网络专项补充规定》（分类 `life_service`，含特征条款 `9876MB`），返回 `doc_id=3223ea95-da3c-4067-9c14-ae15cf6023e2`，worker 向量化完成（`ready=true`）。
  2. **停用前（`ACTIVE`）提问**：`hit_before_expire.doc_cited = true`，`has_9876MB = true`，回答正文明确引用【资料2】并输出 `9876MB` 条款。
  3. **置停用（`PATCH` `effective_status='EXPIRED'`，HTTP `200`）后再提问**：`after_expire.doc_cited = false`，`has_9876MB = false`，模型如实回复「未查到《云南财经大学校园网络专项补充规定》」。
  4. **清理**：`DELETE` 临时文档返回 `200`（`delete_status=200`），数据库已清理。
- **判定**：**PASS**

### 2. Q31（E-06 Agent 禁用降级与安全恢复）
- **接口核对**：`PATCH /api/v1/admin/agents/{id}` 的 `AgentUpdate` schema 不含 `enabled` 字段；实际开关端点为 `POST /api/v1/admin/agents/{id}/toggle`（`admin_agents_router.py:252`）。
- **本轮独立实测**：
  1. 调用 `POST /api/v1/admin/agents/{academic_id}/toggle` 传入 `{"enabled": false}`。
  2. 以学生账号提问「选课和学分有什么规定？」：编排降级为 `meta_agents=["general"]`、`done_agents=["general"]`，`citations_count=0`，返回 `reply_len=629` 的通用框架回答，无 500 异常、无捏造校规条文。
  3. 立即调用 `POST .../toggle` 传入 `{"enabled": true}`，核验 `restored=true`（及后续 DB 核查 11 个 Agent 全部 `enabled=t`）。
- **判定**：**PASS**

### 3. Q32（C-02 / H-07 故障注入与备用模型降级）
- **依据证据**：`evidence/v1.1/m1_probes.json`（`Q32` 章节）。
- **实测链路**：
  1. 记录原 `base_url`（`https://api.deepseek.com`），注入不合法出站地址触发安全拦截，在 `ai_usage_logs` 留下 `status="FAILED"`, `is_fallback=false`, `error_code="UNSAFE_OUTBOUND_URL"`。
  2. Gateway 自动切换至可用备用模型，留下 `status="SUCCESS"`, `is_fallback=true`, `model_name="deepseek-chat"`，`status=200` 正常返回答复与 3 条引用。
  3. 复原 `base_url` 至 `https://api.deepseek.com` 并验证后续常规请求 `is_fallback=false, status="SUCCESS"`。
- **判定**：**PASS**
