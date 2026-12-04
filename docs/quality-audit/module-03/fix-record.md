# module-03 修复记录（fix-record）

- 修复批次：module-03（阶段 5 AI 网关/RAG/知识库/对话）初审 P1 定向修复
- 修复执行：CodeArts 主控 Agent + 后端 AI C2
- 修复日期：2026-12-05
- 审查报告：`docs/quality-audit/module-03/initial-audit-report.md`（结论：不通过，3×P1）
- **修复 Commit：`54780bb`**（4 文件 +533/-73，零混入 knowledge/chat 业务/前端）
- 基线：`e08d939`（阶段 5 冻结代码基线；HEAD fda9a35 无代码差异）

---

## M03-P1-01：连接目标绑定（四条出站路径）

| 项 | 内容 |
|---|---|
| 问题 | 校验 DNS 结果后仍以原主机名发请求，无法证明实际连接目标 |
| 修复 | `net_guard` 新增受控出站层：`SafeTarget`/`make_safe_target`/`resolve_safe_target`（解析+全结果校验 fail-closed，绑定校验 IP）/`build_safe_client`（follow_redirects=False）/`prepare_safe_request`（URL host→校验 IP；`Host` 头=原主机名；`extensions={"sni_hostname": 原主机名}` 保留 TLS SNI 与证书主机名校验）。四条路径（`_iter_stream_deltas`/`_request_chat`/`_request_embeddings`/`test_config`）全部改走该层 |
| 测试（离线 MockTransport） | `test_outbound_stream/chat/embeddings/test_config_binds_validated_ip`：断言实际 `request.url.host == 校验IP`、`Host` 头=原主机名、`extensions["sni_hostname"]`=原主机名（四条链路各一） ✅ |

## M03-P1-02：首正文 8s 固定截止

| 项 | 内容 |
|---|---|
| 问题 | 首包循环每轮重新取 8s，usage-only 帧会重置窗口 |
| 修复 | 每次尝试一次性 `first_body_deadline = min(attempt_start+8s, 全局 30s deadline)`；首正文循环等待恒取 `first_body_deadline - now`（≤0 立即 `_FirstPacketTimeout`）；usage-only 帧不重置 |
| 测试（虚拟时钟） | `test_first_body_deadline_not_rearmed_by_usage_frames`：正文前多条 usage-only 帧累计 >8s → FIRST_PACKET_TIMEOUT、切 BACKUP（is_fallback=true 双流水） ✅ |

## M03-P1-03：显式完成标志 vs 提前 EOF

| 项 | 内容 |
|---|---|
| 问题 | `[DONE]` 与自然 EOF 不可区分，部分正文后提前结束可被记 SUCCESS 并发 done |
| 修复 | 上游适配器记录完成标志（`[DONE]` 或 `choices[0].finish_reason` 非 null）；未见标志而 EOF → 抛 `_StreamPrematureEnd`：`yielded_any=False` → 按首包失败可切备用；`yielded_any=True` → FAILED/STREAM_BROKEN、**不切备用**、向上抛 AiProviderUnavailable（下游仅 SSE `error` 帧，无 `done`）。`_classify_error` 增补 `PREMATURE_EOF` |
| 测试（离线） | `test_stream_complete_done_marker_succeeds`（[DONE]+finish_reason→SUCCESS）；`test_stream_premature_eof_after_body_broken_no_fallback`（部分正文后 EOF→FAILED/STREAM_BROKEN、备用未调用）；`test_stream_premature_eof_zero_body_triggers_fallback`（零正文 EOF→首包失败切备用，PREMATURE_EOF + SUCCESS 双流水） ✅ |

## 实跑验证（真实退出码）

| 项 | 结果 |
|---|---|
| compileall（net_guard + ai_gateway + 两个测试文件） | exit 0 |
| `tests/test_ai_gateway_and_quotas.py -v` | **30 passed，exit 0**（原 22 + 新增 8） |
| `tests/test_chat_and_rag.py -v` | 9 passed，exit 0 |
| 全量 `pytest tests/ -q` | **89 passed / 0 failed，exit 0**（52.37s） |
| 边界核验 | `git show --name-only 54780bb` 恰 4 文件，零混入 knowledge/chat 业务/前端 |

## 未验证项（如实标注，不计入签收）

1. 真实模型 / 真实 Embedding 端到端（无 API Key）；
2. M03-P1-01 的 HTTPS live TLS 握手（已用离线替身证明请求携带校验 IP + 原主机名 + `sni_hostname`；容器内 httpcore 1.0.9 源码确认支持该扩展，但未做 live 联调）；
3. 浏览器实测（前端 error/done/无终态关闭三态需离线 mock 浏览器验证）。

## 复测请求

请独立复核 `54780bb`：
1. 逐条确认 M03-P1-01~03 修复（含离线用例断言）；
2. 按同一冻结提交运行全量与专项回归；
3. 补浏览器证据与受控环境真实模型联调（如项目负责人提供 Key）；
4. 复测通过前，阶段 5 维持"未验收"。