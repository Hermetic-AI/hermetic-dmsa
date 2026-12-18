# Architecture

> hermetic-dmsa 的 5 层架构图与数据流。

## 5 层架构

```
┌────────────────────────────────────────────────────────────┐
│ L5  Integrations（用户可见的接入点）                        │
│     - Claude Code (.mcp.json)                              │
│     - OpenCode (opencode.json)                             │
│     - Hermes Agent (SKILL.md)                              │
└────────────────────────────────────────────────────────────┘
                            │ stdio JSON-RPC 2.0
┌────────────────────────────────────────────────────────────┐
│ L4  MCP Server (dmsa.mcp_server)                           │
│     - 7 个工具暴露给 Agent                                  │
│     - 协议：JSON-RPC 2.0 + MCP 2025-06-18                  │
└────────────────────────────────────────────────────────────┘
                            │
┌────────────────────────────────────────────────────────────┐
│ L3  Tool-Use Backpropagation (dmsa.toolbp)                 │
│     - JSON Schema AST 投影 + 编辑指令                       │
│     - ToolBPEngine 把 feedback 翻译成 schema update        │
└────────────────────────────────────────────────────────────┘
                            │
┌────────────────────────────────────────────────────────────┐
│ L2  Semantic Gradient Aggregation (dmsa.gradient)          │
│     - 零依赖哈希嵌入（HDBSCAN 可选）                        │
│     - 单链接聚类 + 静态融合 + 条件分支生成                   │
│     - SGAAggregator 编排完整流程                            │
└────────────────────────────────────────────────────────────┘
                            │
┌────────────────────────────────────────────────────────────┐
│ L1  Memory Layer (dmsa.memory)                             │
│     - 封装 pmd.ProvenanceDAG                                │
│     - 暴露 add_memory / query_lineage / snapshot / search   │
└────────────────────────────────────────────────────────────┘
                            │
┌────────────────────────────────────────────────────────────┐
│ L0  pmd (analysis/pmd_skeleton — Provenance-aware Memory DAG)│
└────────────────────────────────────────────────────────────┘
```

## 数据流（端到端）

```
用户反馈 / tool call 失败
    │
    ▼
[1] dmsa_tool_call / dmsa_add_memory  ──→ 写入 PMD DAG (creator chain 完整)
    │
    ▼
[2] dmsa_feedback(target_node_id, feedback_text)
    │  ┌──────────────────────────────────────────────────┐
    │  │ SGAAggregator.aggregate()                        │
    │  │   ├─ 嵌入 (HashEmbedder)                          │
    │  │   ├─ 聚类 (FallbackSingleLinkBackend)             │
    │  │   ├─ 融合 (StaticFusion / RuleBasedFusion)        │
    │  │   ├─ 冲突检测 (ConflictDetector)                  │
    │  │   └─ 条件分支 (ConditionalBranchSynthesizer)      │
    │  └──────────────────────────────────────────────────┘
    │
    ▼
[3] AGSAggregationResult { clusters, fused_gradients, ... }
    │
    ▼
[4] dmsa_apply_gradient(target_type="schema", target_id=tool_name)
    │  ┌──────────────────────────────────────────────────┐
    │  │ ToolBPEngine.project()                           │
    │  │   ├─ parse_schema  → SchemaNode 树              │
    │  │   ├─ feedback → EditOp (UpdateLeafOp / ...)      │
    │  │   ├─ apply_edit_op (copy-on-write)              │
    │  │   └─ 返回新 ToolSchemaNode (version+1)            │
    │  └──────────────────────────────────────────────────┘
    │
    ▼
[5] schema 更新后写入 PMD DAG
    │
    ▼
[6] 下一轮 tool call 成功
```

## 严格依赖规则

- Layer N **只能** import Layer < N
- 不允许反向 import（防止循环依赖）
- L4 (MCP server) 之上 = L5 (Integrations) — 集成层只通过 MCP 协议调用
- L0 (pmd) 是叶子，不依赖任何 dmsa 模块
- `dmsa.console` 是 **L4 旁路运维层**：可 import L1–L4 的公共 API，但禁止 import
  `benchmarks.*`（评测代码不是安装包的一部分）

详见 `AGENTS.md`。

## 运维控制台（dmsa.console）

`dmsa-console` 是本机运维入口，覆盖记忆管理、评测、数据集与策略训练四大板块，
也是项目唯一的前端控制台。`dmsa-memory-browser`（`dmsa.inspect.memory_browser`，
单文件 `memory-explorer.html` + 标准库 `http.server`）只作为 **FastAPI 不可用环境的
零依赖只读备胎**保留：CLI 默认端口让位为 8766，避免与本控制台默认 8765 冲突
（容器部署在 compose 里显式固定 8765，不受 CLI 默认值影响）。

```
dmsa-console (CLI)
    │
    ▼
FastAPI 应用（默认 127.0.0.1；缺省生成并持久化访问令牌，--no-auth 可关闭）
    ├─ api/*        只读 / 写 / 任务 三级依赖（security.py）
    ├─ services/*   纯逻辑：只读分析、产物索引、任务模板与队列、沙箱、清单校验、审计
    └─ static/      零构建零 CDN 的原生 ES Modules + 手写 SVG/Canvas 图表
```

`services/` 的关键子模块：`memory_service`（只读分析）、`scope_utils`（`user#repo` 分区键
拆分）、`eval_index` / `eval_artifact` / `eval_types` / `eval_rows` / `eval_summary` /
`eval_board` / `eval_sidecar`（产物摘要、榜单与 sqlite 侧车索引）、`job_templates` /
`job_runner` / `job_store` / `job_queue`（白名单 argv、持久化历史与并发 1 的队列）、
`rsi_service` / `rsi_store` / `rsi_traces` / `rsi_labels` / `training_import` /
`policy_sandbox`（RSI 只读、标注、评测→标注桥接与沙箱）、`dataset_registry` /
`dataset_files` / `manifest_validator` / `distractor_gen`（数据集与清单）、
`console_audit`（只追加审计）。`app.py` 里的 ASGI 审计中间件记录 `/api/` 下所有变更请求。

安全与口径约束：

- 默认只读；`--allow-writes` / `--allow-jobs` / `--allow-models` 三个独立开关，缺一即 403。
- 评测只能通过白名单子进程模板发起：`sys.executable -m benchmarks.*`、`shell=False`、
  `cwd=repo_root`，输出必须落在 `benchmarks/results/` 内；绝不暴露 `--agent-argv`、
  `--model`、`--api-key-env`；批量跑只能通过参数矩阵入队，队列并发固定为 1。
- 只读分析走独立的 `mode=ro` SQLite 连接；写操作与检索共用一个惰性创建的 `CodingMemory`
  实例并由同一把 `RLock` 串行化。
- 所有评测响应强制 `official_score: null` 并附带“本地代理指标”徽章；`relevant_ids`
  必须人工勾选，禁止自动标注；评测→标注桥接只创建可回放轨迹，绝不写标签。
- 前端零构建零 CDN，仓库内用 `tools/frontend_check.mjs` 与 `tools/frontend_smoke.mjs`
  做 import 图、ESM 语法、路由契约与"视图根节点必须有子节点"的自动检查。
