# 阶段 5 T5 · 真模型 SSE 与 32 题评测证据（C-STAGE5-REALMODEL@1）

- 执行时间：2026-12-12 18:00~18:10（+0800），评测 `generated_at=2026-12-12 18:07:24`
- 基线：`bfa573c`；运行库 `campusmind`（alembic 0005，37 张业务表）
- 结论：**PASS（凭据可用，真模型 SSE 与 32 题评测均已实跑）**，但含 2 项遗留：
  1) `confirmation_required` 在真实链路**未触发**（路由层无法产出持有写工具的 `business_execution`，详见 §4）；
  2) 32 题中 **Q29 FAIL**（多 Agent 长回答疑似被生成预算截断，详见 §6）。
- 约束遵守：未修改任何代码/配置，未提交 git，本文件与 `eval32_run.json` / `eval32_report_raw.md` 均不含任何密钥明文或密文。

---

## 1 凭据可用性核查（不打印密钥）

### 1.1 运行库 `ai_model_configs`（只读查询）

```
$ docker exec campusmind-postgres psql -U campusmind -d campusmind -Atc \
  "select name, model_type, provider, priority_role, (base_url is not null and base_url<>'') as has_base_url, \
          length(base_url) as base_url_len, (encrypted_api_key is not null and encrypted_api_key<>'') as has_enc_key, \
          length(encrypted_api_key) as enc_key_len, api_key_preview from ai_model_configs order by priority_role, name"
千问（备用）|CHAT|deepseek|BACKUP|t|24|t|84|sk-****21b3
DeepSeek-主力|CHAT|openai_compatible|PRIMARY|t|24|t|84|sk-****21b3
阿里百炼|EMBEDDING|openai_compatible|PRIMARY|t|49|t|192|sk-****qmhQ
exit_code=0
```

（`api_key_preview` 为系统掩码值，非明文；明文与 `encrypted_api_key` 均未打印。）

```
$ docker exec campusmind-postgres psql -U campusmind -d campusmind -Atc \
  "select name, priority_role, base_url, model_name, timeout_seconds from ai_model_configs order by priority_role,name"
千问（备用）|BACKUP|https://api.deepseek.com|deepseek-chat|30
DeepSeek-主力|PRIMARY|https://api.deepseek.com|deepseek-chat|30
阿里百炼|PRIMARY|https://dashscope.aliyuncs.com/compatible-mode/v1|text-embedding-v3|30
exit_code=0
```

| 检查项 | 期望 | 实际 | 结论 |
|---|---|---|---|
| `ai_model_configs` 存在 | 存在 | 3 行（CHAT PRIMARY + CHAT BACKUP + EMBEDDING PRIMARY） | PASS |
| base_url 可用（非空） | 非空 | 3/3 非空 | PASS |
| api_key 可用（密文非空、可解密） | 可解密 | 3/3 解密成功（明文长度 35/35/116，前缀 `sk-`，末 4 位与 preview 一致） | PASS |
| enabled 判定 | 启用 | 本表无 `enabled` 列，启用由 `priority_role ∈ {PRIMARY,BACKUP}` 表达；3 行均为 PRIMARY/BACKUP（无 DISABLED） | PASS |

解密可用性探针（容器内进程内存校验，脚本只打印布尔量与长度，不打印密钥）：

```
$ docker exec -i campusmind-api python - <<'PY'   # 在读 tx 内 select 配置 → decrypt_api_key → 打印布尔/长度
[BACKUP/千问（备用）] decrypt_ok=True plain_len=35 starts_sk=True preview_tail_match=True
[PRIMARY/阿里百炼]    decrypt_ok=True plain_len=116 starts_sk=True preview_tail_match=True
[PRIMARY/DeepSeek-主力] decrypt_ok=True plain_len=35 starts_sk=True preview_tail_match=True
exit_code=0
```

### 1.2 上游连通性 / 凭据有效性（`GET /models`，只打印状态码与响应前 120 字符）

```
$ docker exec -i campusmind-api python - <<'PY'   # 用 DB 密文解密后请求 base_url + /models
[BACKUP/千问（备用）] GET /models -> HTTP 200 | {"object":"list","data":[{"id":"deepseek-flash",...
[PRIMARY/阿里百炼]    GET /models -> HTTP 200 | {"object":"list","data":[{"id":"MiniMax/MiniMax-M4",...
[PRIMARY/DeepSeek-主力] GET /models -> HTTP 200 | {"object":"list","data":[{"id":"deepseek-flash",...
exit_code=0
```

`HTTP 200` 判定为 **凭据有效**（无效 Key 会返回 401）。

### 1.3 环境变量中的模型 Key（只记录变量名与是否存在）

```
$ docker exec campusmind-api sh -lc "env | cut -d= -f1 | sort" | grep -iE "key|token|llm|model|openai|dashscope|deepseek|qwen|api"
ACCESS_TOKEN_EXPIRE_HOURS
APP_MASTER_KEY
GPG_KEY
VITE_API_BASE_URL
```

| 变量名 | 是否存在 | 说明 |
|---|---|---|
| `APP_MASTER_KEY` | 存在 | AES 主密钥（解密 DB 中模型 Key 用），非模型 Key 本身 |
| `ACCESS_TOKEN_EXPIRE_HOURS` | 存在 | 业务配置，非模型 Key |
| `GPG_KEY` | 存在 | 基础镜像继承变量，非模型 Key |
| `VITE_API_BASE_URL` | 存在 | 前端地址，非模型 Key |
| `OPENAI_API_KEY` / `DASHSCOPE_API_KEY` / `DEEPSEEK_API_KEY` 等模型 Key | **不存在** | 容器环境变量中无任何模型 Key |

结论：**凭据来源为运行库 `ai_model_configs`（3 条全部可解密且上游 200），环境变量中无模型 Key**。

---

## 2 网络偏离：容器 DNS 返回 Docker Desktop fake-ip（已临时修复）

### 2.1 现象（首次 SSE 抓包即失败）

```
$ python scripts/... # 首次 SSE 探针
event: meta  {"intent_type": "GENERAL", ...}
event: error {"code": "AI_PROVIDER_UNAVAILABLE", "message": "AI 服务繁忙，请稍后再试"}
ELAPSED_S 0.18
```

```
$ docker exec campusmind-postgres psql ... "select created_at, provider, model_name, status, error_code, error_detail, latency_ms from ai_usage_logs order by created_at desc limit 2"
2026-12-12 10:02:02|deepseek|deepseek-chat|FAILED|CONNECT_ERROR|ConnectError: All connection attempts failed|14
2026-12-12 10:02:02|openai_compatible|deepseek-chat|FAILED|CONNECT_ERROR|ConnectError: All connection attempts failed|36
```

api 容器日志同时显示 `connect_tcp.started host='192.168.65.254' port=443` → `ConnectError`，即容器把上游域名解析成了 Docker Desktop 的 fake-ip（`/etc/hosts` 中已有 Docker 注入行）：

```
$ docker exec campusmind-api cat /etc/hosts
192.168.65.254        api.deepseek.com
fdc4:f303:9324::254   api.deepseek.com
192.168.65.254        dashscope.aliyuncs.com
fdc4:f303:9324::254   dashscope.aliyuncs.com
...
$ docker exec campusmind-api python -c "import socket; print(socket.getaddrinfo('api.deepseek.com',443,proto=socket.IPPROTO_TCP))"
[('192.168.65.254', 443), ('220.197.201.66', 443), ('fdc4:f303:9324::254', 443, ...)]
```

宿主机侧对照（宿主可直连，说明不是凭据/上游问题）：

```
$ curl -s -o /dev/null -w "deepseek ip=%{remote_ip} code=%{http_code}\n" -m 12 https://api.deepseek.com/models
deepseek ip=2408:8740:d4fc:335::1a code=401     # 未带 Key → 401，上游可达
```

### 2.2 临时修复（仅容器运行时 `/etc/hosts`，不改仓库、不改 compose）

1. `sed -i` 就地改写失败（`/etc/hosts` 为单文件 bind mount，无法 rename）：`sed: cannot rename /etc/sedPRqarW: Device or resource busy`，`EXIT=4`；
2. 改用 Python 就地读写（同一 inode 覆盖），把 Docker 注入的 fake-ip 行替换为宿主机解析到的真实 IPv4：

```
$ docker exec -i -u root campusmind-api python - <<'PY'   # 逐行替换 api.deepseek.com / dashscope.aliyuncs.com 映射后去重写回
39.96.198.249 dashscope.aliyuncs.com
220.197.201.66 api.deepseek.com
exit_code=0
$ docker exec campusmind-api python -c "import socket;print('resolve', socket.gethostbyname('api.deepseek.com'), socket.gethostbyname('dashscope.aliyuncs.com'))"
resolve 220.197.201.66 39.96.198.249
```

修复后容器到 `220.197.201.66:443` / `39.96.198.249:443` TCP 可达，`/models` 返回 200（见 §1.2）。

| 项 | 内容 |
|---|---|
| 影响面 | 仅 `campusmind-api` 容器的 `/etc/hosts`（运行时文件，非仓库文件、非 compose 配置） |
| 回滚方式 | `docker restart campusmind-api` 后 Docker 会重建 `/etc/hosts`，恢复注入的 fake-ip 行（同时上游会再次不可达） |
| 长期修复 | 需在 Docker Desktop DNS / 宿主代理层解决域名解析（属环境问题，非本任务代码范围） |
| 副作用 | 修复前那 1 次对话在 `ai_usage_logs` 留下 2 条 `FAILED/CONNECT_ERROR`（PRIMARY+BACKUP 各 1），已如实保留 |

---

## 3 演示账号真实 SSE 抓包（PASS）

**复现方式**（抓包脚本位于仓库外 `C:\Windows\Temp\t5_sse_probe.py`，未纳入版本库）：`POST /api/v1/auth/login` → `POST /api/v1/conversations` → `POST /api/v1/conversations/{id}/messages {"content": ..., "stream": true}`，按 `\n\n` 切帧并统计 `event:` 名。

### 3.1 只读工具调用 → `tool_call` 帧实际出现

```
$ python C:/Windows/Temp/t5_sse_probe.py student1@ynufe.edu.cn Demo@12345 \
    "我的课表和最近的考试安排是怎样的？帮我梳理一下。"
LOGIN 200
CREATE_CONV 200
SSE_HTTP 200 ctype text/event-stream; charset=utf-8
ELAPSED_S 5.85
FRAME_EVENTS {"meta": 1, "citations": 1, "tool_call": 4, "delta": 771, "done": 1}
exit_code=0
```

原始帧（节选，完整原文见抓包临时文件，已随执行记录核对）：

```
event: meta
data: {"user_message_id": "e3bf6b53-...", "intent_type": "ACADEMIC", "stage": "retrieving_knowledge", "agents": ["student_agent"], "route_source": "rule"}

event: tool_call
data: {"phase": "start", "tool_name": "get_student_schedule", "ok": null, "summary": ""}

event: tool_call
data: {"phase": "end", "tool_name": "get_student_schedule", "ok": true, "summary": "ok"}

event: tool_call
data: {"phase": "start", "tool_name": "get_exam_schedule", "ok": null, "summary": ""}

event: tool_call
data: {"phase": "end", "tool_name": "get_exam_schedule", "ok": true, "summary": "ok"}

event: done
data: {"assistant_message_id": "d019fcee-...", "conversation_title": "课表与考试安排梳理", "model_name": "deepseek-chat", "is_fallback": false, "usage": {"prompt_tokens": 5608, "completion_tokens": 771}, "remaining_quota": 27, "agents_involved": ["student_agent"]}
```

### 3.2 第二次抓包（写意图，未触发确认帧）

```
$ python C:/Windows/Temp/t5_sse_probe.py student1@ynufe.edu.cn Demo@12345 \
    "请直接帮我提交一个宿舍空调不制冷的报修申请，我的宿舍是荟华苑101。"
SSE_HTTP 200
ELAPSED_S 3.02
FRAME_EVENTS {"meta": 1, "citations": 1, "delta": 274, "done": 1}
event: meta data: {"intent_type": "CAMPUS_LIFE", "agents": ["campus_life"]}
event: done data: {"model_name": "deepseek-chat", "is_fallback": false, "usage": {"prompt_tokens": 2847, "completion_tokens": 274}, "agents_involved": ["campus_life"]}
exit_code=0
```

### 3.3 `confirmation_required` 未触发的原因（代码级定位）

| 环节 | 证据 | 结论 |
|---|---|---|
| 意图 → agent_key 规则表 | `backend/app/modules/chat/intent_router.py` `SIM_AGENT_ROUTING`（"教学任务/班级通知/学习计划/任务/作业/演示数据/我的课表/模拟课表/我的日程/模拟成绩/我的报修/我的通知"）无 `business_execution` 条目 | 规则通道不会产出写工具 Agent |
| LLM 分类建议 agents | `backend/app/modules/chat/prompts.py` `INTENT_SYSTEM_PROMPT` 仅示例 `academic/service/campus_life/campus_qa` | LLM 通道不产出 `business_execution` |
| 工具白名单 | `backend/app/modules/chat/tools/registry.py` `DEFAULT_AGENT_TOOLS`：`personal_assistant` 仅 `kb_search/datetime/calculate`；写工具（`create_study_plan`/`create_personal_task`/`publish_class_notice`/`submit_repair_order`/`apply_scholarship` 等）**全部只在 `business_execution`** | 其余 Agent 无写工具 → 不会产出草案 |
| agents 为空时的候选顺序 | `orchestrator.resolve_plan`：`registry.resolve(intent_type)` + `mode=SINGLE` 时 `items[:1]`；DB `agent_registry.sort_order`：`service=4` < `personal_assistant=11` < … < `business_execution=16` | 即使 LLM 返回空 agents，SERVICE_GUIDE 也先选 `service`（V1.0 技能，无写工具） |

结论：**`confirmation_required` 的帧实现正确（`backend/tests/test_v11_sse_frames.py` 用 stub 覆盖并通过），但真实链路中没有任何路由路径把对话派给持有写工具的 `business_execution` 或 `personal_assistant`（后者无写工具），因此本次两次写意图抓包均未出现该帧。** 这是产品路由缺口，不是凭据/网络问题；T-11「学习计划预览/确认」的真模型自证因此缺失（其非真模型部分由 T3 覆盖）。

---

## 4 真实模型用量（`ai_usage_logs`）

```
$ docker exec campusmind-postgres psql -U campusmind -d campusmind -Atc \
  "select usage_date, status, model_name, count(*), max(latency_ms) from ai_usage_logs \
   where created_at > now()-interval '40 minutes' group by 1,2,3 order by 4 desc"
2026-12-12|SUCCESS|deepseek-chat|91|14625
2026-12-12|SUCCESS|text-embedding-v3|38|610
2026-12-12|FAILED|deepseek-chat|2|36
```

- 91 次 CHAT 成功（含意图路由、主/子 Agent 与 32 题评测），38 次 Embedding 成功；
- 2 条 FAILED 即 §2 修复前的 `CONNECT_ERROR`（PRIMARY+BACKUP），其后无新增失败；
- 本轮无 `is_fallback=true` 的成功切换（主模型未故障，符合预期）；
- 全程 `model_name=deepseek-chat`，`is_fallback=false`。

---

## 5 服务器时间/额度旁证

- 演示账号 `student1@ynufe.edu.cn` 3 次对话后 `remaining_quota` 由 30 → 27（`done` 帧字段），说明配额记账在真实链路生效。

---

## 6 32 题黄金评测（实跑结果）

```
$ python scripts/eval_32_questions.py --help        # 先确认参数
usage: eval_32_questions.py [-h] [--base-url BASE_URL] [--email EMAIL] [--password PASSWORD]
                            [--out-json OUT_JSON] [--out-md OUT_MD] [--only ONLY] [--dry-run] [--timeout TIMEOUT]
exit_code=0

$ python scripts/eval_32_questions.py --base-url http://127.0.0.1:8000 \
    --out-json evidence/v1.1/eval32_run.json --out-md evidence/v1.1/eval32_report_raw.md
[1/32] Q01 PASS route=CAMPUS_RAG agents=campus_qa citations=2 latency=5225ms
...
[24/32] Q24 MANUAL ... 需人工判定：前置条件：该文档已在后台置 EXPIRED，应立即停止引用并拒答
[29/32] Q29 FAIL route=- agents=academic,service citations=1 latency=7998ms 回复疑似截断（长文末尾未完整收尾：'，选课的核心学分底线是每'）
[31/32] Q31 MANUAL ... 前置条件：后台禁用 Academic Agent，测完恢复
[32/32] Q32 MANUAL ... 前置条件：主模型故障注入，检查 ai_usage_logs FAILED+SUCCESS(is_fallback=true)
完成：总数 32，通过 28，失败 1，待人工判定 3
JSON：evidence/v1.1/eval32_run.json
MD：evidence/v1.1/eval32_report_raw.md
exit_code=0
```

JSON 头部对应字段：`generated_at=2026-12-12 18:07:24`、`base_url=http://127.0.0.1:8000`、`total=32`、`passed=28`、`failed=1`。

| 题号 | 判定 | 说明 |
|---|---|---|
| Q01~Q23、Q25~Q28、Q30 | PASS | 28 题通过（路由、引用、耗时与判定条件均满足） |
| **Q29** | **FAIL** | 多 Agent SEQUENTIAL（academic + service）长回答被截断，结尾停在 "…选课的核心学分底线是每"；`failure_reason` 原文："回复疑似截断（长文末尾未完整收尾…）"。疑与子 Agent 生成预算（`orchestrator._SUBAGENT_MAX_TOKENS=320` / merge 预算）相关，**属代码行为问题，本任务不改代码，需另行评估修复** |
| Q24 | MANUAL | 前置条件未满足：需先把目标文档置 `EXPIRED` 再验"停止引用并拒答" |
| Q31 | MANUAL | 前置条件未满足：需先禁用 Academic Agent |
| Q32 | MANUAL | 前置条件未满足：需注入主模型故障，验证 BACKUP 接管与 `is_fallback=true` 流水 |

辅助产物：`evidence/v1.1/eval32_report_raw.md`（32 题原始回答与判定明细，1614 行）。

---

## 7 演示数据复位

```
$ docker exec campusmind-api sh -lc "cd /app && python -m app.cli seed-v11-demo --force"
[seed-v11-demo] 租户 ynufe force=True 完成：users=8，students=5，teachers=3，profiles=8，classes=2，courses=6，enrollments=20，grades=20，exams=3，assignments=2，submissions=5，schedules=9，agents=6
SEED_EXIT=0
```

- 退出码 `0`，演示域计数与 T2 基线一致；清理范围仍限定演示邮箱用户与 `is_mock_data=true` 行，不删除真实/非演示数据。
- 本任务期间产生的会话/消息/评测记录保留（属本次执行证据，不在 seed 清理范围内）。

---

## 8 待补跑清单

1. **Q29 截断修复后重跑**（需先评估 `_SUBAGENT_MAX_TOKENS` / merge 预算），当前记为 FAIL。
2. **Q24 / Q31 / Q32 三项人工判定题**：分别在"文档置 EXPIRED""禁用 Academic Agent""主模型故障注入"前置条件下重跑；Q32 还需核对 `ai_usage_logs` 出现 `FAILED` + `SUCCESS(is_fallback=true)`。
3. **`confirmation_required` 真实链路不可达**：需产品/路由决策是否允许 `business_execution`（或给 `personal_assistant` 注册写工具）被意图层选中；在此之前 T-11 真模型部分只能按"帧实现已验证（单测）+ 链路未触发"记录。
4. **容器 DNS fake-ip 修复为临时措施**：`campusmind-api` 重启后失效，重跑前需重复 §2.2 或从环境层根治。

---

## 9 契约（C-STAGE5-REALMODEL@1）核对

| 契约要素 | 本文件位置 | 结果 |
|---|---|---|
| 凭据存在性（DB / 环境变量，不打印密钥） | §1 | 3 条 DB 配置可解密且上游 200；环境变量无模型 Key |
| SSE 原始帧抓包（`tool_call`/`confirmation_required`） | §3 | `tool_call` 实抓 4 帧；`confirmation_required` 未出现并给出代码级原因 |
| `eval32_run.json` 摘要（total/passed/failed） | §6 | 32 / 28 / 1（+3 MANUAL），`evidence/v1.1/eval32_run.json` |
| 复位演示数据与退出码 | §7 | `seed-v11-demo --force` EXIT=0 |
| 命令/输出摘要/退出码/结论/待补跑 | §1~§8 | 全部给出，结论 PASS（含 2 项遗留） |