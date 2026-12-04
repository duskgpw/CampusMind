# module-03 修复任务说明（M03-P1-01~03，依据 initial-audit-report.md）

- 基线：**`e08d939`**（阶段 5 冻结提交，文档基线 fda9a35）
- 审查结论：不通过，3×P1；**修复后交独立复测，不得自行标记阶段 5 验收**
- 依据：`docs/quality-audit/module-03/initial-audit-report.md`（行号精确）
- 纪律：离线测试为主（无真实 Key）；如实标注未验证项；写集严格隔离。

---

## M03-P1-01：连接目标绑定（四条出站路径）
- **问题**：`net_guard` 校验 DNS 结果后，`gateway._iter_stream_deltas`（L336-353）/`_request_chat`（L387-404）/`_request_embeddings`（L423-445）/`service.test_config`（L208-222）仍以**原主机名**发起请求——不能证明实际连接目标就是受检地址（DNS 重绑定窗口）。
- **修复要求**：统一受控出站传输层（建议新增 `core/net_guard.py` 内的受控 client 工厂，如 `build_safe_client(url)`）：
  1. 解析并校验全部结果后，**将连接目标绑定为校验过的 IP**（URL host 替换为 IP）；
  2. **保留原主机名验证**：设置 `Host` 请求头为原主机名；HTTPS 场景通过 httpcore 的 `extensions={"sni_hostname": original_host}`（httpx≥0.23 支持）或等价机制保留 SNI 与证书主机名校验；
  3. 四条路径**全部改走该受控客户端**，禁止任何路径绕过；
  4. `follow_redirects=False` 保持。
- **测试（离线传输替身）**：mock 传输层断言实际请求目标 host 为**校验后的 IP**、`Host` 头为原主机名、SNI/证书校验参数为主机名；四条调用链各一条用例（stream/chat/embeddings/test_config）。

## M03-P1-02：首正文 8s 固定截止
- **问题**：`_chat_stream` 首包循环（L236-255）每轮 `min(8s, remaining)`——收到“仅 usage 无正文”帧后下一轮重新获得 8s，首正文可超过 8s。
- **修复要求**：每次模型尝试计算一次性 `first_body_deadline = min(attempt_start + 8s, global_deadline)`；循环内等待一律取 `first_body_deadline - now`（≤0 立即 `_FirstPacketTimeout`），**usage-only 帧不得重置**。
- **测试（虚拟时钟）**：正文前连续收到多条仅含 usage 的帧（累计超过 8s）→ 判首正文超时、切 BACKUP（is_fallback=true 双流水），总耗时符合 8s 窗口。

## M03-P1-03：区分显式完成标志与提前 EOF
- **问题**：`_iter_stream_deltas`（L356-376）将 `data: [DONE]` 的 break 与 `aiter_lines` 自然结束（EOF）同视为迭代正常结束；已吐部分正文但无完成标志的回复可被记 SUCCESS 并向前端发 `done`。
- **修复要求**：上游适配器显式区分：
  1. **完成标志**：`[DONE]`，或最后一帧 `choices[0].finish_reason` 非 null（兼容供应商）；
  2. 收到任一完成标志 → 正常结束；
  3. **未见完成标志而流 EOF**：若 `yielded_any=False` → 按首包失败（可切备用）；若 `yielded_any=True` → 抛内部“提前结束”异常 → 外层按 STREAM_BROKEN 记 FAILED、**不切备用**、下游仅 SSE `error` 帧（无 done）。
- **测试（离线）**：
  1. 完整结束（含 `[DONE]`）→ SUCCESS + done（既有用例保持）；
  2. 部分正文后提前 EOF（无 `[DONE]`/`finish_reason`）→ FAILED/STREAM_BROKEN、备用未被调用、chat 层仅 error 帧无 done；
  3. 零正文 + 提前 EOF（首包阶段）→ 按首包失败可切备用。

---

## 验收（主控收口口径）
1. 上述三组新测试全绿 + `tests/test_ai_gateway_and_quotas.py`、`tests/test_chat_and_rag.py` 专项全绿；
2. **全量** `pytest tests/` 0 failed（工作树预跑 + 主控提交后纯净复跑）；
3. 修复记录（fix-record）逐条映射 M03-P1-01~03 + 真实退出码；
4. 不触碰 knowledge/chat 业务逻辑（chat 层已正确处理网关抛错）/前端；不标记阶段 5 验收。

## 写集
`backend/app/core/net_guard.py`、`backend/app/modules/ai_gateway/{gateway,service,schemas}.py`、`backend/tests/test_ai_gateway_and_quotas.py`（如需 error 帧断言可加 `backend/tests/test_chat_and_rag.py`）。