# CampusMind Agent 架构与 RAG 流程设计（S2-05 交付物 · 冻结版）

- 文档版本：V1.0（冻结）｜日期：2026-12-04｜编制：AI 核心 Agent（主控审核）
- 依据：《系统架构设计》§七、§八、§九；手册 §10（五类业务 Agent / 多 Agent 协作 / 有限自主）；ADR-007 升级版

---

## 一、两类"Agent"的区分（防混淆）

| 类别 | 含义 | 本项目实例 |
|---|---|---|
| **开发协作 Agent（五 Agent）** | 开发阶段的协作角色 | 主控 / 前端 / 后端 / AI 核心 / 测试部署 |
| **运行时业务 Agent（平台功能）** | 系统运行中处理用户请求的智能体 | Master + Campus QA / Academic / Campus Life / Service |

本文档只描述**运行时业务 Agent**。

## 二、五类业务 Agent 定义（agent_registry 种子）

| agent_key | 名称 | 支持意图 | 可用工具 | 依赖知识 |
|---|---|---|---|---|
| `master` | Master Agent | 全部（调度者） | —（不直接回答） | — |
| `campus_qa` | Campus QA Agent | `CAMPUS_RAG`、`GENERAL_CAMPUS` | kb_search, doc_search, datetime | 校园知识库（全分类） |
| `academic` | Academic Agent | `ACADEMIC` | kb_search, doc_search, datetime, calculate | 教务管理/学生手册/奖助政策分类 |
| `campus_life` | Campus Life Agent | `CAMPUS_LIFE` | kb_search, doc_search, datetime | 生活服务分类（食堂/宿舍/网络/校历） |
| `service` | Service Agent | `SERVICE_GUIDE` | kb_search, doc_search, info_digest | 办事指南（service_guides + 指南类文档） |

补充意图：`HYBRID`（校园事实+通用建议，campus_qa 主 + general 生成）、`OUT_OF_SCOPE_PRIVATE`（确定性拦截，不调 Agent）。

## 三、Master Agent 调度协议

```text
输入：user_message、最近 4 轮上下文、guide_context_id?
1) 规则快速通道（关键词/指代模式）→ 命中直接得 intent
2) 未命中 → LLM 意图分类（temperature=0，usage_type=INTENT_ROUTER，不计额度）
3) 输出结构（JSON，强校验）：
   { "intent": "CAMPUS_RAG|ACADEMIC|CAMPUS_LIFE|SERVICE_GUIDE|HYBRID|OUT_OF_SCOPE_PRIVATE|GENERAL",
     "rewritten_query": "含主语的独立检索词",
     "agents": ["campus_qa"],              // 按 agent_registry enabled 过滤
     "execution_mode": "SINGLE|SEQUENTIAL|PARALLEL" }
4) 前置守卫：限流 → 日配额 → 越界拦截（OUT_OF_SCOPE_PRIVATE 直接确定性回复，不调模型）
5) 调度：按 agents 顺序/并行调用各 Skill；记录 agent_run_logs
6) 整合：结果去重/摘要 → 质量检查（无依据则拒答）→ 生成最终回答（SSE）
```

**失败语义**：意图分类失败 → 兜底 `GENERAL`（status=PARTIAL 记录）；某 Skill 失败 → 降级该子任务，其余照常整合；全部失败 → `error` 帧（AI_PROVIDER_UNAVAILABLE），不消耗额度。

## 四、BaseAgentSkill 统一协议

```python
class StreamEvent:  # meta / citations / delta / error 的通用事件
    type: str; payload: dict

class SkillContext:
    user: User; conversation_id: str; query: str
    history: list[dict]; guide_context_id: str | None
    gateway: LLMGateway; retriever: KnowledgeRetriever

class BaseAgentSkill(ABC):
    skill_id: str                       # = agent_key
    display_name: str
    supported_intents: list[str]
    tool_whitelist: list[str]

    @abstractmethod
    def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]: ...
```

**SkillRegistry**：启动时从 `agent_registry`（enabled=true）加载；DB 变更后刷新（TTL 缓存）；未注册的意图 → GENERAL 兜底。新增 Agent = 注册表新增记录 + 代码提供对应 Skill 实现（内置五类）；未来可通过配置选择内置实现或通用 RAG 实现（保留扩展点）。

## 五、内置工具规范

| 工具 | 签名 | 用途 | 白名单约束 |
|---|---|---|---|
| `kb_search` | `(query, top_k) -> chunks` | 知识库检索 | 全部 Agent |
| `doc_search` | `(query, category) -> docs` | 文档元数据检索 | campus_qa/academic/campus_life/service |
| `datetime` | `() -> str` | 当前日期时间（Asia/Shanghai） | 全部 |
| `calculate` | `(expr) -> str` | AST 白名单安全计算 | academic/campus_qa |
| `info_digest` | `(items) -> str` | 信息整理摘要 | service |

工具调用规则：参数先校验；异常静默降级（不注入 tool_results）；单次请求工具调用上限 3 次；所有调用写入执行日志（工具名列表）。

## 六、有限自主限制（手册 §10.4）

| 参数 | 默认 | 说明 |
|---|---|---|
| MAX_AGENT_ROUNDS | 3 | 最大调度轮次（超出强制整合返回） |
| AGENT_TIMEOUT_SECONDS | 20 | 单 Agent 执行上限 |
| TASK_TIMEOUT_SECONDS | 30 | 全程上限（SSE 兜底） |
| MAX_TOOL_CALLS | 3 | 单请求工具调用上限 |
| MAX_PARALLEL_AGENTS | 2 | 并行 Agent 上限（服务器资源考虑） |

## 七、多 Agent 协作流程

1. **SINGLE**：单一意图 → 单 Skill（如选课规则 → academic）；
2. **SEQUENTIAL**：复合意图（教务规定 + 办事材料）→ 依次 academic → service → Master 摘要整合；
3. **PARALLEL**：互不依赖子任务（生活指南 + 校历）→ asyncio.gather（≤2）→ 合并去重；
4. **降级**：任一子任务失败 → 用可用结果整合 + status=PARTIAL；
5. **日志**：每次任务写一条 `agent_run_logs`（task_id、route_decision、agents_involved、execution_mode、duration_ms、status、result_summary≤500 字）。

## 八、五案例验收映射（手册 §10.6）

| 案例 | 用户问题示例 | 期望路由 | 验收点 |
|---|---|---|---|
| 一 | 学校基本情况 | campus_qa | RAG 检索 + 引用 |
| 二 | 选课规则 | academic | 教务分类检索 |
| 三 | 食堂/宿舍/网络 | campus_life | 生活分类检索 |
| 四 | 怎么办某项证明 | service | 指南类检索 + 流程回答 |
| 五 | 教务规定 + 办事材料 | SEQUENTIAL（academic+service） | 多 Agent 整合 + 日志 agents_involved 含两个 |

## 九、RAG 全链路（与 Agent 协同）

1. **入库**：上传 → ARQ → 解析/扫描件判定 → 清洗 → 切片（600/100）→ 批量 Embedding（bailian text-embedding-v3，1024 维）→ 单事务落库 → READY；
2. **检索**：Master 改写查询 → `kb_search`（查询向量 + pgvector 余弦）→ 强过滤（tenant/READY/ACTIVE/未过期）→ 阈值 0.45 → top_k 6；
3. **生成**：切片 + 指南上下文包 `<untrusted_campus_docs>` → 系统提示词（含拒答指令）→ 流式生成；
4. **引用**：citations 帧（document_id 聚合去重：标题/来源/日期/摘要）；无依据 → "暂未检索到可靠依据"；
5. **状态联动**：文档 EXPIRED → 检索立即屏蔽；删除 → 切片级联清除。

## 十、与 SSE 协议的对接（C-CHAT-SSE 兼容）

- `meta` 帧：`stage`（routing/retrieving/agent_running/generating）、`agents` 可选；
- `citations` 帧：RAG/混合场景下发；
- `delta` 帧：增量文本；
- `done` 帧：`remaining_quota`、`conversation_title`、`agents_involved` 可选；
- `error` 帧：上游失败/全部 Agent 失败。

## 十一、冻结声明

本文件冻结五类业务 Agent 的调度协议、Skill 协议、工具白名单、有限自主参数、执行日志结构与 RAG 协同规则。阶段 6（CM-AI-005 等）必须严格按本文件实现；任何协议变更须 RFC 并经项目负责人批准。