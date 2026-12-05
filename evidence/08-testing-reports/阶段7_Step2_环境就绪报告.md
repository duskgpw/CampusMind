# 阶段 7 · Step 2 环境就绪报告（第一棒：真实联调全栈）

- 任务：Q7-C / task-49（测试与部署工程师 E6）
- 日期：2026-12-06
- 范围：`scripts/**`、`docker-compose.yml`、`backend/app/cli.py`、`campus-data/files/**`；**未修改任何业务代码**。
- 本报告**不构成阶段 7 验收通过**，仅证明「真实联调全栈 + 分类/指南预置 + 语料入库脚本」已就绪，等待负责人录入真实模型 Key 与补充语料。

---

## 一、判定结论

**环境就绪：是（真实栈已拉起并保持运行，未挂 mockllm）。阶段 7 验收：未签收。**

| 项 | 结果 |
| --- | --- |
| PostgreSQL / Redis | `healthy`（沿用既有容器） |
| campusmind-api（8000） | 运行中，`/api/v1/health` = `healthy`，db/redis 均 `up` |
| campusmind-worker（ARQ） | 运行中，已注册 `process_document`，连接 Redis 成功 |
| campusmind-web（5173） | 运行中，首页 `/` 200、`/login` 200、静态资源 200、`/api` 代理登录成功 |
| mockllm | **未启动**（`docker ps` 无 mock 容器） |
| 知识分类 | **7 / 7**（API 与数据库双向核验） |
| 办事指南 | **4 / 4**（`PUBLISHED`，API 与数据库双向核验） |
| 管理员账号 | 已幂等创建，`ADMIN` + `ACTIVE`，API 登录返回 token |
| 语料入库脚本 | 已交付，dry-run 实跑通过（真实上传待模型 Key） |
| 真实模型/Embedding 端到端 | **未验证**（负责人尚未录入 Key，无 EMBEDDING 配置） |

---

## 二、给负责人的直接可用信息

### 2.1 前端登录地址

```
http://localhost:5173
```

### 2.2 管理员账号（本地演示用，禁止用于生产）

| 项 | 值 |
| --- | --- |
| 邮箱 | `admin@ynufe.edu.cn` |
| 密码 | `Admin123456` |
| 角色 / 状态 | `ADMIN` / `ACTIVE` |
| 租户 | `ynufe`（云南财经大学） |

> 说明：`.env` 中 `INITIAL_ADMIN_EMAIL/PASSWORD` 为空，本管理员由 `scripts/seed_admin.py` 幂等写入；重复执行会把该账号密码重置为上述值并确保 `ADMIN/ACTIVE`。

### 2.3 语料放置目录

```
D:\CampusMind\campus-data\files\
```

支持 `.md` / `.pdf` / `.docx` / `.txt`。文件名以 `_` 或 `.` 开头的文件会被入库脚本跳过（如 `_采集说明.md`）；`SCAN_TEST_扫描件拦截验证.pdf` 会被纳入扫描（用于验证扫描件拦截）。

### 2.4 入库脚本用法

脚本：`scripts/ingest_campus_data.py`

- 分类映射：优先按文件名前缀（`ACADEMIC_AFFAIRS_` 等 7 类编码），其次按中文关键词，最后回退台账分类，默认 `service_guides`。
- 来源：按文件名与 `campus-data/README.md` 台账资料名称做最长公共子串匹配（≥4 字）取 `来源 URL`，未匹配则回退 `https://www.ynufe.edu.cn`；`publisher` 固定 `云南财经大学`。
- 行为：管理员登录 → 查分类 → multipart 上传 `POST /api/v1/admin/knowledge/documents`（`file/title/category_id/source_url/publisher/effective_status`）→ 轮询 `GET /api/v1/admin/knowledge/documents/{id}` 至 `READY`/`FAILED` → 逐文件打印最终状态与汇总。

```bash
# 1) 先预演（只打印映射，不登录不上传）
MSYS_NO_PATHCONV=1 docker run --rm --network campusmind_default \
  -v "D:/CampusMind/scripts:/scripts:ro" \
  -v "D:/CampusMind/campus-data:/campus-data:ro" \
  campusmind-api:latest python /scripts/ingest_campus_data.py --dry-run

# 2) 真实批量入库（去掉 --dry-run；可按需追加 --skip-existing）
MSYS_NO_PATHCONV=1 docker run --rm --network campusmind_default --env-file .env \
  -v "D:/CampusMind/scripts:/scripts:ro" \
  -v "D:/CampusMind/campus-data:/campus-data:ro" \
  campusmind-api:latest python /scripts/ingest_campus_data.py

# 可选参数：--files-dir --ledger --api --email --password --poll-timeout --poll-interval --skip-existing
```

> 当前 dry-run 实跑输出：扫描到 `SCAN_TEST_扫描件拦截验证.pdf`，映射 `service_guides`、`publisher=云南财经大学`、`source_url=https://www.ynufe.edu.cn`，台账 20 条解析成功。

---

## 三、运行拓扑（当前保持运行，未拆除）

| 容器 | 镜像 | 端口 | 挂载 / 网络 | 状态 |
| --- | --- | --- | --- | --- |
| `campusmind-postgres` | `pgvector/pgvector:pg16` | 5432 | 网络 `campusmind_default` | Up (healthy) |
| `campusmind-redis` | `redis:7-alpine` | 6379 | 网络 `campusmind_default` | Up (healthy) |
| `campusmind-api` | `campusmind-api:latest` | 8000 | `campusmind_uploads:/storage/uploads`，`--env-file .env`，`ENV=dev` | Up |
| `campusmind-worker` | `campusmind-api:latest` | — | 同一 uploads 卷 + 同 env/network，命令 `python -m app.worker` | Up |
| `campusmind-web` | `node:20-alpine` | 5173 | `frontend/dist:/web/dist:ro`、`serve_spa_proxy.mjs:/scripts/...:ro` | Up |

- 实际启动命令（api / worker / web 与任务指令一致）：

```bash
docker run -d --name campusmind-api --network campusmind_default -p 8000:8000 \
  --env-file .env -e ENV=dev -v campusmind_uploads:/storage/uploads \
  campusmind-api:latest uvicorn app.main:app --host 0.0.0.0 --port 8000

docker run -d --name campusmind-worker --network campusmind_default --env-file .env \
  -e ENV=dev -v campusmind_uploads:/storage/uploads campusmind-api:latest python -m app.worker

docker run -d --name campusmind-web --network campusmind_default -p 5173:5173 \
  -v "D:/CampusMind/frontend/dist:/web/dist:ro" \
  -v "D:/CampusMind/scripts/serve_spa_proxy.mjs:/scripts/serve_spa_proxy.mjs:ro" \
  node:20-alpine node /scripts/serve_spa_proxy.mjs --port 5173 --dist /web/dist \
  --api http://campusmind-api:8000
```

- 前端 `frontend/dist` 已存在（构建于 2026-12-05 20:22），本次未重建；`/api` 由容器内代理转发至 `campusmind-api:8000`，SSE 逐块管道不缓冲。
- **未启动 `mockllm`**。

---

## 四、预置结果（幂等实跑）

### 4.1 数据库迁移与系统种子

| 命令 | 结果 |
| --- | --- |
| `alembic upgrade head`（一次性容器） | 成功，退出码 0 |
| `python -m app.cli init-system` | 成功：租户/配额/4 分类/5 Agent 均已存在（跳过），退出码 0 |

### 4.2 新增脚本

| 脚本 | 作用 | 幂等实跑结果 |
| --- | --- | --- |
| `scripts/seed_admin.py` | 创建/修正本地管理员 `admin@ynufe.edu.cn` | 首跑创建；复跑打印「已重置密码并确认 ADMIN/ACTIVE」 |
| `scripts/seed_categories_guides.py` | 补齐 3 分类 + 4 条办事指南 | 首跑创建 3 分类 + 4 指南；复跑全部「已存在，跳过」 |
| `scripts/ingest_campus_data.py` | 语料扫描/分类/台账映射/上传/轮询 | `--dry-run` 实跑通过；映射逻辑另用合成文件名验证通过 |

> 两个 Python 预置脚本在容器内运行需 `-e PYTHONPATH=/app`，否则会命中镜像内 site-packages 的旧 `app` 包；脚本 docstring 已写明完整命令。

### 4.3 知识分类（7）

| 序号 | 编码 | 名称 | 来源 |
| --- | --- | --- | --- |
| 1 | `academic_affairs` | 教务管理 | `cli.py` 原有 |
| 2 | `student_handbook` | 学生手册 | `cli.py` 原有 |
| 3 | `aid_policy` | 奖助政策 | `cli.py` 原有 |
| 4 | `life_service` | 生活服务 | `cli.py` 原有 |
| 5 | `school_overview` | 学校概况 | Step 2 新增 |
| 6 | `colleges` | 学院院系 | Step 2 新增 |
| 7 | `service_guides` | 办事指南 | Step 2 新增 |

### 4.4 办事指南（4，均 `PUBLISHED`）

| 标题 | 分类 | 归属部门 |
| --- | --- | --- |
| 学生证补办 | 教务办事 | 教务处 |
| 在读与学籍证明开具 | 教务办事 | 教务处 |
| 校园一卡通挂失补办 | 生活服务 | 后勤服务集团 / 校园卡管理中心 |
| 学费住宿费缴纳指引 | 财务缴费 | 财务处 |

> 每条正文均标注「本流程为公开信息整理，最终以云南财经大学官方最新通知为准」；`created_by` 指向预置管理员。

---

## 五、验证结果（真实执行，命令与结果）

| # | 验证项 | 命令 / 方式 | 实际结果 |
| --- | --- | --- | --- |
| 1 | 健康检查 | `curl http://localhost:8000/api/v1/health` | `{"status":"healthy","db":"up","redis":"up"}` |
| 2 | 前端首页 | `curl -o /dev/null -w '%{http_code}' http://localhost:5173/` | `200`，`<title>CampusMind</title>` |
| 3 | 前端登录页 | `curl http://localhost:5173/login` | `200` |
| 4 | 前端静态资源 | `curl http://localhost:5173/assets/index-Dgyn9q01.js` | `200` |
| 5 | Web `/api` 代理 | `POST http://localhost:5173/api/v1/auth/login` | `code=OK`，返回 `access_token` |
| 6 | 管理员登录（直连 API） | `POST http://localhost:8000/api/v1/auth/login` | `code=OK`，`role=ADMIN` token 正常 |
| 7 | 分类数量（API） | `GET /api/v1/admin/knowledge/categories` | `categories_total=7` |
| 8 | 指南数量（API） | `GET /api/v1/guides?page_size=100` | `guides_total=4`，4 条均 `PUBLISHED` |
| 9 | 数据库直查 | `psql -c "select count(*) ..."` | `knowledge_categories=7`、`service_guides=4`、`admin(ACTIVE)=1` |
| 10 | Worker 启动 | `docker logs campusmind-worker` | `Starting worker for 1 functions: process_document`，Redis 连接成功 |
| 11 | 语料 dry-run | 容器内执行 `--dry-run` | 台账 20 条解析，`SCAN_TEST_扫描件拦截验证.pdf` 映射正确 |
| 12 | 台账 URL 清洗 | 合成文件名映射复验 | `jwc/lib/www` 等 URL 已剔除中文备注，输出纯 URL |

---

## 六、未完成 / 限制项（如实标注）

1. **真实模型 Key 未录入**：`ai_model_configs` 尚无真实 CHAT/EMBEDDING 配置，故「真实对话/流式回答/真实 Embedding 向量化」尚未验证；这是负责人下一步动作（后台「模型与配额」填写 DeepSeek + 百炼 Key）。
2. **语料真实入库未执行**：当前 `campus-data/files/` 仅有扫描件负例与采集说明，20 份真实语料因官网网络受限未落盘；`ingest_campus_data.py` 已就绪，待负责人放入真实文件后一键入库。
3. **无 EMBEDDING 配置时上传文档会停在 `FAILED`**：Worker 会真实消费任务但因缺少向量模型失败；验收 READY 需先配置 Embedding Key（预计 Step 3）。
4. **扫描件负例 FAILED 未实测**：为避免在无模型 Key 状态下污染文档表，本次未真实上传 `SCAN_TEST_扫描件拦截验证.pdf`；dry-run 已确认其被扫描并映射。
5. **GLM/备模型与 32 题评测未执行**：均依赖真实 Key，不在本棒范围。
6. **本报告不构成阶段 7 验收**；阶段 5 遗留未验证项亦未核销。

---

## 七、负责人下一步动作（保持当前环境不拆除）

1. 浏览器打开 `http://localhost:5173`，用 `admin@ynufe.edu.cn / Admin123456` 登录。
2. 「管理后台 → 模型与配额」录入 3 条模型并点击「连通测试」：
   - CHAT/PRIMARY：`DeepSeek-V3`，`https://api.deepseek.com`，`deepseek-chat`（DeepSeek Key）
   - CHAT/BACKUP：`通义千问-Plus`，`https://dashscope.aliyuncs.com/compatible-mode/v1`，`qwen-plus`（百炼 Key）
   - EMBEDDING/PRIMARY：`百炼Embedding-v3`，`https://dashscope.aliyuncs.com/compatible-mode/v1`，`text-embedding-v3`（百炼 Key）
3. 将真实语料放入 `D:\CampusMind\campus-data\files\`，然后执行 §2.4 的入库命令（建议先 `--dry-run` 核对映射，再真实上传）。
4. 通知 Team Leader 执行 Step 3（批量入库 → 32 题真实评测 → 阶段 5/7 闭环）。