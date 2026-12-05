## Coding Memory HTTP API (development subset)

集成模式见 [DMSA + RSI](integrated-rsi.md)。`create_app(memory, api_key, rsi=None)`
可注入 `IntegratedRSI(memory, models=False)`。启用时 `/search` 额外返回 `trace_id`；
认证 `/feedback` 保存标签并自动提案、回放和门禁激活；`/rsi/evolve` 可重试，
`/rsi/rollback` 只接受当前 scope 已保存版本。模型开关不影响固定门禁。

需要完整请求/响应、运行命令与 Agent 测试步骤，请先看 [Coding Memory 实操指南](coding-memory-guide.md)。

`from dmsa.mcp_server.http import create_app` 提供无认证 `GET
/health` 与受认证 `POST /add`、`POST /search`、`GET /status`、`GET /metrics`。
认证接受 Bearer、Token 或
`X-Api-Key`。调用方注入的 CodingMemory 归调用方管理；HTTP CLI 管理自己的实例。
消息 content 可为字符串或 `{type: "text", text: ...}` parts；只支持纯文本。
搜索由 `user_id` 隔离，`options` 仅接受空数组。`/v1/runs` 尚未实现。

`GET /status?scope=<id>` 复用 stdio 的 `status_payload`，额外补 `uptime_seconds`、
`embedding.{enabled,fingerprint}` 与 `vector_index`（`sqlite` 或 `qdrant`），用来回答
"配置到底生效了吗"；`GET /metrics` 返回本进程的 `get_registry().export()` 快照加
`uptime_seconds`。两者都不含凭据、请求原文或模型响应。指标随进程重启清零。

安装 `.[http]` 后 `dmsa-memory-http --profile sparse-dev` 运行离线稀疏开发
模式。`competition` profile 要求显式 endpoint、embedding key 与
`text-embedding-v4` 模型，缺失模型不使用隐式默认值。随附固定 PMD 源码包支持
独立 checkout 和 Docker 部署，见[部署说明](deployment.md)。

CLI 支持 `DMSA_MEMORY_API_KEY_FILE` / `DMSA_EMBEDDING_API_KEY_FILE` 挂载密钥；
非空环境值与对应文件同时提供会抛出 `ConfigError`，CLI 转为不带敏感内容的退出。
`dmsa-memory-smoke` 验证 `/health`、`/add` 与 `/search`，`--search-only` 只验证
相同 request 的已持久化证据，`--health-only` 无需 key 且不写入。

# MemoryLayer API

`from dmsa.memory import MemoryLayer` 的公开导入和方法签名保持稳定。

## 存储配置

`MemoryLayer(config=MemoryLayerConfig(storage_path="path/to/memory.sqlite"))`
创建 SQLite 存储并在新实例中恢复节点和 prompt context。父目录按需创建，
路径使用 `pathlib.Path.expanduser()` 展开。默认 `:memory:` 使用内存存储。
显式 `store=` 始终优先于配置；调用方管理 store 生命周期。
初始化失败抛出 `MemoryLayerError`，其 details 包含配置路径。
CLI 的 `--storage` 和全局配置 `storage.path` 使用同样的接线。

## 检索与更新

- `retrieve(query, k=10)` 与 `lineage_aware_search(query, k=10, depth=2,
  alpha=0.6, beta=0.3, gamma=0.1)` 需要 embedder，否则抛出 `MemoryLayerError`。
- 只有 `status=ACTIVE` 且未过期的节点进入候选集；到期条件为
  `created_at + ttl <= 当前时间`。过滤发生在初始向量候选截断之前，
  lineage 扩展结果也过滤。`k <= 0` 返回空列表。
- 排序保留 PMD 的 cosine/proximity/importance 加权公式和初始 `2*k` 种子策略。
  lineage 的历史拓扑保留，因此不可检索节点仍可作为图路径的一部分。
- `apply_text_gradient(...)` 要求 `requires_grad=True` 且
  `grad_learning_rate > 0`，否则抛出 `MemoryLayerError`，不创建 successor。
- `add_memory(..., parents=[...])` 的缺失父节点错误仍为 `MissingParentError`。

## 快照与序列化

`snapshot` / `list_versions` 继续委托 PMD。SQLite 上的 `rollback` 会抛出
`MemoryLayerError`：当前 PMD rollback 只恢复 live DAG，不能安全回写持久数据库；
可通过 detached export/import 恢复某个内存快照。
`export_state` / `import_state` 保留 `dmsa.memory.v1` 格式。
导入产生独立内存副本，保留 payload 的配置元数据，但不会重新打开并修改其原始数据库。

PMD 从仓库随附的固定 Apache-2.0 源码发行包安装，参见[分发说明](deployment.md)。

## CodingMemory

`from dmsa.memory import CodingMemory, SourceMessage, SearchPolicy` 提供独立于 DAG 的
scope coding evidence API。`CodingMemory(path, embedder=None, policy=None, vector_index=None)` 接受 SQLite
路径；`add(request_id, user_id, session_id, messages)` 幂等保存有序 `SourceMessage`
并返回 scope revision；冲突抛出 `CodingMemoryConflictError`。`search(query, user_id,
top_k, policy=None)` 返回含稳定切片 ID、来源引用文本和 RRF 分数的 `SearchHit`。临时
policy 可用于配对检索，不会修改实例默认策略。`delete_scope(user_id, repo="")` 删除 scope 数据，
不带 `repo` 时连同该用户的全部仓库子域一起清理，带 `repo` 时只清理该分区；
`corpus_state(user_ids)` 返回同一事务读取的 `CorpusState(revision, fingerprint)`，
`corpus_fingerprint(user_ids)` 为其指纹快捷方式，`close()` 关闭连接。
校验错误抛出 `CodingMemoryValidationError`。可选 embedder 要求 fingerprint/name、dimension
和 `embed_batch(texts)`；可选 `embed_query(text)` 允许非对称 query/document embedding。
向量与 fingerprint 一起持久化，scope 超出 policy 的
`dense_scan_limit` 时默认 SQLite dense 检索拒绝运行。可选 `VectorIndex` 实现通过
scope/fingerprint 过滤召回向量候选；`QdrantVectorIndex(url, timeout=5, api_key=None)` 需
安装 `hermetic-dmsa[vector]`。Qdrant 候选经 SQLite 再次验证 scope。细节与适用边界见
`docs/algorithms/coding-memory.md`。查询向量化失败（上游故障或返回非法向量）时，本次检索
降级为纯稀疏通道并返回结果，不抛错也不返回 5xx，降级计入 `dmsa.search.dense_degraded`。
`add(...)`、`search(...)`、`delete_scope(...)` 与 `save_repo_snapshot(...)` 都接受可选的
`repo` 关键字参数；`dmsa.memory.scope_key(user_id, repo)` 返回实际分区键（`repo` 为空时即
`user_id`，否则为 `user#repo`）。分隔符 `#` 不允许出现在 `user_id` 或 `repo` 中，否则
`scope_key` 抛 `CodingMemoryValidationError`，因为复合键必须能反向归属才能按用户完整清理。
`max_chars` 按 Python 字符长度计量，`max_tokens` 使用公开的
`dmsa.memory.estimate_tokens` 确定性 UTF-8 字节预算代理，并非模型 tokenizer。SQLite 使用带 scope
约束的索引与 FTS 结构；FTS 虚表按 `trigram` 三元组分词，所以中英混排查询可召回，短于 3 个
字符的词项（如 `db`、两字中文词）改由 scope 内 LIKE 子串通道兜底。存储初始化会执行幂等
schema migration，旧数据库可直接打开，分词器为 `unicode61` 的历史库会被自动重建索引。
`SearchPolicy.experience_weight`（默认 `1.0`，范围 `[0, 10]`）调节可追溯经验卡的轻量
适用性先验；设为 `0` 可在配对回放中禁用该 rerank，而不改变来源记录或召回通道。
`SearchPolicy.anchor_weight`（默认 `0.6`，范围 `[0, 10]`）控制代码锚点召回通道的 RRF 权重：
锚点来自轨迹原文里的 diff 头、代码块 `path=`、类/函数定义、测试 id 与堆栈帧，写入
`code_anchors` 表并按 scope 索引；设为 `0` 可在配对回放中关闭该通道。命中证据的来源头之后
会追加一行 `[anchors] path::symbol; ...`。
`CodingMemory.save_repo_snapshot(user_id, root, repo="")` 用标准库 `ast` 扫描工作区 Python 文件，保存
仓库相对路径、文件指纹与限定符号；检索时把路径已消失或符号已改名的历史证据标注 `[stale]`
并轻微降权，但原文仍然返回。没有快照时不做失效判断。快照写入与检索相同的分区，因此
仓库级失效标注只作用于该 `repo` 的历史证据。
`SearchPolicy.skeleton_depth`（默认 `6`，范围 `[0, 40]`）控制证据装包时追加的 `[skeleton]`
代码结构行数，设为 `0` 关闭；`SearchPolicy.relation_window`（默认 `0`，范围 `[0, 20]`）开启后
会按 `code_relations`（`defines_symbol` / `touches_file` / `validates_test`）对已选证据做一次
同目标关系扩展，扩展项分数打折后排在原始命中之后。两者都只影响装包，不新增召回通道。
`SearchPolicy.evidence_limit`（默认 `200`）、`score_floor_ratio`（默认 `0.45`）、
`min_evidence`（默认 `4`）、`per_path_limit`（默认 `12`）与 `per_session_limit`（默认 `40`）
共同约束单次检索返回的证据条数：`top_k` 只是上限，返回条数还会被分数下限、单会话与单路径
限额、字符/token 预算截断。默认额度与外部契约固定的 `top_k=100` 同量级，避免把请求量压到
个位数。`SearchPolicy.adjustment_weight`（默认 `0.25`，范围 `[0, 10]`）缩放证据质量调分，
使其不会整体压过通道 RRF 排名。装包的来源头额外带 `[path=…]` 与 `[symbol=…]`；历史整文件
写入按来源消息整体剔除，续接片不再被当成现行代码注入。
写入时同一 session 的多轮消息会合并成一条 `[episode]` 会话级经验卡（症状、根因、最终补丁与
验证结论），只有存在补丁且其后有显式验证时才生成；原始消息切片保持不变。
持久向量按 float32 字节存放（1024 维约 4KB），并带一列正文摘要用于内容寻址复用：同一段正文
在同一模型下只计算一次向量，重复正文直接复用，检索结果不变。

## CodingMemory 扩展能力

以下能力与 [Coding Memory 扩展能力](algorithms/coding-memory-extensions.md) 一一对应，
全部是工程增强，不构成论文结论，也不声称提升编码任务成功率。

### 写入门控与遗忘

`CodingMemory.add_guarded(request_id, user_id, session_id, messages, policy=None, repo="",
author="")` 返回 `AdmissionResult(revision, decision, degraded="")`；`AdmissionDecision` 带
`admitted` / `reason` / `novelty` / `duplicate_of` / `rival_author`。判定原因只有 `novel`（正常写入）、
`idempotent`（幂等重试，返回原 revision）、`empty_content`（拒绝）、
`redundant`（同作者近似重复，拒绝）与 `conflict_candidate`（跨作者近似重复，保留并登记
写冲突）。`CodingMemory.add(...)` 语义不变，仍返回 scope revision。门控阈值由
`SearchPolicy.admission_similarity`（默认 `0.95`，范围 `[0, 1]`）给出。

`degraded` 记录稠密通道的降级原因，只有三个取值：`""`（未降级）、`"embedding"`（嵌入服务
故障或返回非法向量）与 `"vector_index"`（远端索引写入失败）。降级时写入仍然提交：原文、切片、
倒排词项与 FTS 全部落库，稀疏通道立即可用；`"embedding"` 降级不写向量行，`"vector_index"`
降级仍把向量写进 SQLite，只缺远端索引的点。两种缺口都由
`CodingMemory.reindex_vectors(user_id, repo="", *, max_chunks=0, embed_batch=64,
publish_batch=256)` 事后修复，返回 `ReindexReport(scope, fingerprint, embedded, published,
pending, aborted)`：先补齐当前 fingerprint 下缺向量的切片（待补算集合由 `chunks LEFT JOIN
vectors` 直接算出，没有额外的队列表），再把 SQLite 里已有的向量原样重发布到远端索引。
重发布不调用嵌入模型，因此清空远端索引后可以低成本重建。两个阶段都幂等，中断后重跑安全；
上游仍故障时不抛错，而是把 `"embedding"` 或 `"vector_index"` 写进 `aborted`，已完成的进度
保留。`max_chunks=0` 表示补到没有缺口为止。

`dmsa.memory.MemoryGovernance` 提供治理动作，绑定在 `CodingMemory.governance` 上：
`record_exposure(user_id, chunk_ids, repo="")` 记账曝光、`trust_report(user_id, repo="")`
返回全部条目的信任度与观测计数、`record_verdict(user_id, chunk_ids, repo="", *, confirmed,
contradicted, verified)` 按反馈或任务结果更新计数、`forget(user_id, repo="", *, floor=0.1,
min_age_days=30)` 淘汰长期未使用且低信任的条目、`restore(user_id, chunk_ids, repo="")`
取消淘汰标记。淘汰只打标记不删原文，原文仍可按 ID 追溯。

`dmsa.memory.MemoryStat` 是单条目观测统计，信任度由计数在读取时推导（基线 `0.5`，
确认 `+0.15`、反驳 `-0.1`、验证 `+0.05`，夹在 `[0.02, 1.0]`，再按 30 天半衰期衰减）。
`SearchPolicy.trust_weight`（默认 `0.02`，范围 `[0, 1]`）控制信任度以乘子形式进入排序的
幅度。

`dmsa.gradient.attribution` 提供条目级因果归因：`attribute_feedback` /
`attribute_task` 只消费 Agent 明示的信号，失败类型只有 `coarse_chunk`、
`identifier_confusion`、`stale_evidence` 才反驳召回条目；`attribute_trace_feedback` 与
`attribute_trace_task` 按轨迹的仓库子域定位分区后写入统计。两者已接进
`RetrievalFeedbackStore.feedback_with_attribution(...)` 与
`IntegratedRSI.record_task_result(...)`。

### 端到端有效性度量

`dmsa.gradient.effectiveness.measure_effectiveness(path, scope)` 返回
`EffectivenessReport`：检索侧给 `label_recall` 与 `hit_precision`，任务侧按
`delivered` / `undelivered` / `unlabeled` 分组给任务数与成功率。任务侧是观察性对比
（`observation` 字段显式标注口径），不是受控 A/B；样本不足时各项如实留空（`None`）。

### 程序性记忆

`CodingMemory.add_procedure(request_id, user_id, session_id, messages, repo="")` 从会话
沉淀流程，返回 `Procedure` 或 `None`（没有显式有序步骤时不落盘）。`Procedure` 带
`title` / `steps` / `preconditions` / `verification` / `trigger_terms` / `paths` /
`outcome`；有验证行时 `outcome` 记 `reported_success`，否则 `unknown`。
`CodingMemory.search_procedures(query, user_id, top_k=3, repo="")` 返回
`ProcedureMatch`，其 `score` 是命中词项数。

### 团队作用域与写冲突仲裁

`dmsa.memory.team_scope(team_id, repo="")` 返回带 `team:` 前缀的团队共享作用域键，
成员共享同一证据空间，仓库子域依旧隔离。`CodingMemory.team_scope(team_id, repo="")`
是等价静态方法。

`CodingMemory.conflicts(user_id, repo="", *, status="", limit=20)` 列出 `WriteConflict`
（`id` / `scope` / `chunk_id` / `rival_chunk_id` / `author` / `rival_author` /
`similarity` / `status` / `resolution` / `created_at` / `resolved_at`）。
`CodingMemory.resolve_conflict(user_id, conflict_id, resolution, repo="")` 返回
`ConflictResolution`（`conflict` / `applied` / `confirmed` / `contradicted`）。仲裁结论
只有 `keep_new` / `keep_rival` / `keep_both`；前两者会把结论写回双方的信任计数。

### 多跳检索与召回解释

`CodingMemory.search_explained(query, user_id, top_k, policy=None, repo="", hops=1)`
返回 `RecallExplanation`：`rounds` 是每轮的查询、补充词与候选数（`RecallRound`），
`items` 逐条给 `channels` / `matched_terms` / `paths` / `symbols` / `reason`
（`RecallItem`）。跳数上限 3；扩展只影响候选范围，不改变打分口径。

### 记忆合并与跨仓库迁移

`CodingMemory.consolidate(user_id, repo="", *, min_group=2, limit=500)` 返回
`ConsolidationReport`（`scope` / `groups` / `written` / `skipped`），派生条目保留全部
来源 ID，原始证据不被删除，同一规则重复合并幂等。
`CodingMemory.transfer(user_id, source_repo, target_repo, *, limit=500)` 返回
`TransferReport`（`source_scope` / `target_scope` / `transferred` / `skipped`）；含具体
路径与符号的规则被拒绝并在 `skipped` 里列出泄漏项。
`CodingMemory.consolidation_records(user_id, repo="")` 与
`CodingMemory.transfer_records(user_id, repo="")` 列出历史记录（`ConsolidationRecord` /
`TransferRecord`）。`dmsa.memory.Generalization` 与 `dmsa.memory.RuleGroup` 描述泛化后的
规则与规则组，`transferable` 表示是否可跨仓库迁移。

### 稠密混合检索与重排

`CodingMemory.search_hybrid(query, user_id, top_k, policy=None, repo="", hybrid=None)`
返回 `HybridResult`（`query` / `hits` / `items` / `channels` / `dense_available`）；
`HybridItem` 给出每条证据的 `channels` / `contributions` / `agreement` /
`dense_similarity` / `rerank_delta`。`HybridPolicy`（`dense_weight` /
`agreement_bonus` / `redundancy_penalty` / `rerank_delta` / `rerank_depth` /
`dense_min_similarity`）单独承载混合检索参数，不写进 `SearchPolicy`，因此 RSI 的基线与
回放样本不受影响。没有嵌入器或没有稠密候选时 `dense_available` 为 `False`。

### 时序 as-of 查询

`dmsa.memory.AsOf(revision=None, timestamp=None)` 是时序坐标，至少要给一个坐标，两者
都给时取交集；取值为空、负数或非整数时抛 `CodingMemoryValidationError`。
`revision` 走 `requests.revision`（作用域内每次成功写入递增，历史完整），`timestamp`
走 `memory_stats.created_at`（条目写入时刻的 Unix 秒；写入时同步建立统计行，因此覆盖
全部新写入条目，旧库数据应改用 `revision`）。

`CodingMemory.search_as_of(query, user_id, top_k, as_of, policy=None, repo="")` 返回
`TemporalResult`（`query` / `hits` / `as_of` / `scope_revision`）。过滤在 SQL 层完成，
所有召回通道统一生效；`scope_revision` 给出作用域当前的写入序号。普通
`CodingMemory.search(...)` 的行为不变。

## stdio MCP 工具清单

`dmsa_coding_memory_*` 系列工具只在 stdio MCP（`dmsa-coding-memory-mcp`）暴露；HTTP
路径目前只有 `/add`、`/search`、`/feedback`、`/task_result`、`/rsi/evolve`、
`/rsi/rollback` 与 `/health`，不包含下表。

| 工具 | 参数 | 用途 |
|---|---|---|
| `dmsa_coding_memory_search` | `query`、`top_k`、`task_id?`、`repo?` | 检索证据，返回 `trace_id` |
| `dmsa_coding_memory_record` | `request_id`、`session_id`、`content`、`author?`、`repo?` | 写入经验，回报门控判定 |
| `dmsa_coding_memory_status` | 无 | 确认连接、scope 与当前活动策略 |
| `dmsa_coding_memory_feedback` | `trace_id`、`outcome`、`kind?`、`relevant_ids?` | 保存检索反馈，触发受门禁保护的策略进化 |
| `dmsa_coding_memory_task_result` | `task_id`、`trace_id`、`outcome`、`tests_passed?`、`files_changed?`、`tokens?`、`latency_ms?`、`detail?` | 上报真实任务结果 |
| `dmsa_coding_memory_governance` | `repo?`、`forget?`、`floor?`、`min_age_days?` | 查看信任度，可选执行遗忘淘汰 |
| `dmsa_coding_memory_procedure` | `action?`、`request_id?`、`session_id?`、`content?`、`query?`、`top_k?`、`repo?` | 沉淀或匹配程序性记忆 |
| `dmsa_coding_memory_effectiveness` | 无 | 度量检索侧标签召回率与任务侧分组成功率 |
| `dmsa_coding_memory_conflicts` | `action?`、`conflict_id?`、`resolution?`、`status?`、`limit?`、`repo?` | 列出或仲裁跨作者写冲突 |
| `dmsa_coding_memory_recall` | `query`、`top_k?`、`hops?`、`repo?` | 带召回解释的检索，可做多跳扩展 |
| `dmsa_coding_memory_consolidate` | `repo?`、`min_group?`、`limit?` | 合并重复经验，返回合并报告 |
| `dmsa_coding_memory_transfer` | `source_repo?`、`target_repo`、`limit?` | 跨仓库迁移通用规则，返回迁移报告 |
| `dmsa_coding_memory_hybrid_search` | `query`、`top_k?`、`repo?` | 稠密混合检索，返回融合明细与重排增量 |
| `dmsa_coding_memory_search_as_of` | `query`、`top_k?`、`as_of_revision?`、`as_of_timestamp?`、`repo?` | 时序回看检索，返回当时可见的内容与当前写入序号 |

## Offline RSI

`dmsa.gradient.task_results.TaskResult` 与 `TaskResultStore` 保存真实任务结果
（任务标识、关联 trace、成败、通过测试数、改动文件、token 与耗时），按 scope 隔离且同
`task_id` 幂等；`IntegratedRSI.record_task_result(...)` 与 `IntegratedRSI.task_results(scope)`
提供读写入口。结果只作为事实记录，系统不从失败反推根因，也不会据此直接激活策略。
检索轨迹新增语料指纹、任务标识与仓库分区列，旧库打开时自动补列。
`dmsa.gradient.task_gate.task_cases(scope, traces, labels, outcomes)` 把轨迹、已确认证据与
任务终态拼成 `TaskCase`（只有同时具备终态与确认证据的轨迹才成为样本），
`run_task_gate(memory, baseline, candidate, cases)` 要求候选策略保留每个已成功任务当时被确认
的证据；`TaskGateReport.passed` 为假时 `IntegratedRSI.evolve` 拒绝激活并写
`task_gate_rejected` 事件。没有任何任务样本时门禁是空过（`checked=0`），事件里如实记录。
`dmsa.gradient.meta_evolution.compare_proposers(rsi, scope, budget_replays=6,
proposer_factory=None, observer=None)` 在等回放预算下比较确定性提案器与模型辅助提案器，
返回 `MetaEvolutionReport`（每臂 `status` / `candidates` / `replays` / `accepted` /
最优均值指标 / `error_type`），只写一条 `meta_evolution` 审计事件，不激活任何策略；
`budget_replays` 必须能让每个提案器至少跑一次回放，否则抛 `OfflineRSIError`。
仅当某臂存在通过门禁的候选时才给出 `winner`，平局判给确定性提案器。

`dmsa.gradient.RetrievalPolicy` wraps an immutable validated `SearchPolicy`.
`run_replay(memory, baseline, candidate, cases, ..., development_only=True)`
performs paired real retrieval against the same unchanged corpus snapshot and
binds report hashes to policies, cases, corpus and fixed budgets. `gate(report)`
rejects empty, mismatched, regressing or budget-invalid evidence. The current gate
(`offline-rsi-gate-v2`) additionally requires no per-case recall regression, no per-case NDCG
regression, no token growth on cases without a recall gain, and at least one strict improvement
in recall or ordering quality. `PolicyRegistry.register` accepts only reports
executed in the current process through `run_replay`; it atomically persists
candidates and decisions. `rollback(version)` selects a previously accepted
policy. This API is for development evidence; runtime feedback does not train
or activate policies automatically.
# Coding Memory HTTP API (development subset)

`dmsa.mcp_server.http.create_app(memory, api_key)` exposes authenticated `POST
/add`, `POST /search`, `POST /feedback`, `POST /task_result`, `POST /rsi/evolve`,
`POST /rsi/rollback`, and unauthenticated `GET /health`. `POST /search` accepts an optional
`task_id` that is bound to the retrieval trace; `POST /task_result` stores the verified task
outcome separately from retrieval feedback. `/add` and `/search` also accept an optional
`repo` string that selects the repository partition (`user#repo`); `/add` echoes it back so
callers can confirm which partition was written. It does not close the
injected `CodingMemory`; the CLI owns and closes its own database connection.
Authentication accepts `Authorization: Bearer <key>`, `Authorization: Token
<key>`, or `X-Api-Key`. `/add` accepts string content or text-part arrays; image
parts are rejected. Search is isolated by `user_id`; only empty `options` is
currently supported. The `/v1/runs` protocol is not implemented.

Install `hermetic-dmsa[http]` and run `dmsa-memory-http --profile sparse-dev`
for the explicit local sparse-only profile. `--profile competition` supports
`text-embedding-v4` over the existing OpenAI-compatible adapter, or
`qwen3.7-text-embedding-flash` over the DashScope native API adapter. Qwen uses
`DMSA_EMBEDDING_BASE_URL` as the exact endpoint and supports dimensions
256/512/768/1024/1536/2048/2560; it sends document/query text types separately
and splits batches at 20 inputs. No provider credential or runtime call is
implicit.

`dmsa.gradient.ModelAssistedPolicyProposer` selects only candidates emitted by
deterministic `propose_policy`; outputs remain advisory and must pass `run_replay`
and `gate`. It reads `DMSA_DECISION_BASE_URL`, `DMSA_DECISION_API_KEY`, and
`DMSA_DECISION_MODEL`, with text explanations from `DMSA_TEXT_*`. It does not
automatically activate a policy. No official provider compatibility or
competition scale is claimed.

## 日志 API

`dmsa.observability` 导出日志门面，全部基于 stdlib，无第三方依赖。

| 入口 | 作用 |
| --- | --- |
| `get_logger(name)` | 取 `JsonLogger`，方法 `trace/debug/info/warning/error/exception/log`，关键字参数即结构化字段 |
| `setup_logging(level=None, stream=None, *, fmt=None, log_file=None)` | 服务/CLI 入口装配，未传参时读 `DMSA_LOG_*` 环境变量，返回生效级别 |
| `configure_root(...)` | `setup_logging` 的底层实现，额外支持 `color` 与 `force` |
| `add_logging_args(parser)` / `apply_cli_logging(args)` | 给 argparse 挂 `--log-level/--log-format/--log-file` 并按参数装配 |
| `parse_level` / `parse_format` / `should_colorize` / `quiet_third_party` | 单项解析与三方降噪，非法级别或格式抛 `InvalidConfigValueError` |
| `TextFormatter` / `JsonFormatter` | 可单独使用；两者都输出 `logger:func:line` 与 `trace_id` |
| `trace_context(trace_id)` / `bind_trace_id` / `current_trace_id` | 用 contextvar 给一段调用链绑定 trace ID |

约定：`JsonLogger` 通过 `stacklevel` 上报真实调用点，因此 `func`/`line` 指向业务代码而
不是包装器内部；重复装配日志是幂等的，只替换本模块自己安装的 handler，不影响宿主或测试
框架已挂载的 handler。默认输出流是 stderr，因为 stdio MCP 与若干 CLI 把 stdout 留给协议
和结果本身。

## 指标 API

`dmsa.observability` 同时导出零依赖的 metrics 门面。指标按进程累积，重启清零；要跨进程
看历史仍然依赖 SQLite 审计表，指标只负责"现在这台机器正在发生什么"。

| 入口 | 作用 |
| --- | --- |
| `get_registry()` | 全局注册表；`counter(name)`、`histogram(name, buckets=)`、`count_histogram(name)`、`export()`、`reset()` |
| `timed(latency_name, *, registry=None, buckets=)` | 上下文管理器，写入 `<stem>.latency` / `.calls` / `.failures`，异常原样抛出 |
| `observe_count(name, value, *, registry=None)` | 记录"个数"形态观测，自动使用 `COUNT_BUCKETS` |
| `Counter` / `Histogram` | 单调计数与累积分桶；`Histogram.to_dict()` 附 `min`/`max`/`mean`/`p50`/`p95`/`p99` |
| `DEFAULT_BUCKETS` / `COUNT_BUCKETS` | 延迟（秒，1ms-10s）与规模（1-500）两套桶，按观测量形态选择 |
| `start_span(name, **attrs)` | 退出时把耗时写入 `dmsa.span.<name>.latency`，异常写入 `.failures` |

约定：未观测到的统计量导出为 `null`，不用 `0` 冒充测量结果；落在 `+Inf` 桶的分位数返回
`null`，表示超出量程而不是"很快"。`Counter.inc()` 拒绝负数，抛 `MetricValueError`
（`DMSAError` 与 `ValueError` 双继承，既有 `except ValueError` 兜底不受影响，错误码
`DMSA-0003`）。指标名基数有界：路由名走固定映射，span 名是代码里的字面量。

现有埋点：`dmsa.http.latency`、`dmsa.http.<route>.latency`、`dmsa.http.requests.<4xx|5xx|…>`、
`dmsa.http.health_checks`、`dmsa.search.latency`、`dmsa.search.returned`、
`dmsa.embedding.query.latency`、`dmsa.embedding.batch.latency`、`dmsa.embedding.batch.items`、
`dmsa.vector_index.latency`、`dmsa.vector_index.returned`。健康检查只计数、不进延迟直方图，
否则探针流量会淹没真实请求的延迟分布；`dmsa.search.returned` 直接对应平台写死的 `top_k`
交付契约，比排序质量更该先被看见。

降级埋点（均为 `observe_count` 形态，导出在 `histograms` 里）：写入侧 `dmsa.write.embedding_degraded`（按切片数计，嵌入故障导致的无向量落库）与
`dmsa.write.vector_index_degraded`（按切片数计，远端索引写入失败）；检索侧
`dmsa.search.dense_degraded`（按查询次数计，查询向量化失败导致本次检索退化为纯稀疏通道）；
补算侧 `dmsa.reindex.embedded` / `dmsa.reindex.published` 与失败计数
`dmsa.reindex.embedding_failed` / `dmsa.reindex.publish_failed`。这些计数存在的意义是让降级
可见：稠密通道缺失只影响排序质量，但如果不计数就与"本来就没有稠密证据"无法区分。


## 代码、文本及图文检索

原有纯字符串 Add/Search 和鉴权方式继续可用。`POST /add` 的消息内容及 `POST /search` 的 query 也可用有序部件数组。文本部件形如 `{"type":"text","text":"票号"}`，图片部件形如 `{"type":"image_url","image_url":{"url":"data:image/png;base64,..."}}`。服务端只读内联 JPEG、PNG、WebP，单张解码字节上限 10 MiB，请求总图片上限 30 MiB。重复请求内容冲突返回 409，损坏图片返回 422。细节题的 `data[].content` 可以是保留文本与图片顺序的数组，普通文本命中仍为字符串。

文本选择题可传 `options: ["Paris","Rome"]`，选项不作为用户事实写入。对于支持的事实句式，`valid_at` 接 ISO 日期，`known_at_revision` 指定当时已知的最大写入版本。例：先写入 “Alice reports to Bob.” 和 “Bob lives in Paris from 2023-01-01.”，再用 `{"user_id":"u","query":"Where does Alice's manager live?","valid_at":"2024-01-01","known_at_revision":2}` 取两条原文。图片按同一仓库和版本隔离。

代码检索由 RSI 执行时回传 `policy_version` 和 `trace_id`。比赛 profile 默认使用冻结策略；设置 `DMSA_FROZEN_POLICY` 指向本地已通过验收的 JSON，重启后所有用户使用相同版本。冻结状态下 evolve 返回 `frozen`。离线验收、数据格式与回退见[算法说明](algorithms/diagnostic-evidence.md)。

一次 `/add` 可以包含多个文件修改。每个能定位到补丁的通过结果生成独立经验卡，未验证的修改仍可按原文检索。后来的负面测试会结束该卡的有效期，`known_at_revision` 可以回看当时可见的卡和验证状态。`SearchPolicy.observation_weight` 控制同会话条件观测的权重，`slot_packing=1` 在 Bug 查询时按触发、修改和验证的缺口挑选原文。两项默认值均为零。

比赛容器加载策略时，在原有两个 Compose 文件后追加 `-f deploy/compose.frozen-policy.yaml`，并用 `DMSA_RELEASE_FILE` 指定宿主机已验收的 JSON。容器只读挂载文件。移除该覆盖层并重建服务即可回退到比赛默认策略。每次通过 RSI 的普通代码搜索都能用 `policy_version` 核对实际加载的版本。

### 给拥有代码副本的 Agent 补读一次源码

在解题器所在进程使用 `dmsa.memory.SourceReader`。把允许编辑的当前版本 Python 源码做成“仓内相对路径 → 原文”的字典，传入同一次 Search 已交付的文字和模型已经看过的行号。返回值携带当前路径、从 1 开始的起始行、连续原文、定位方式和当前符号。历史补丁里的行号可能已经移动，读取器在当前快照中重新定位。

~~~python
from dmsa.memory import SourceReader

reader = SourceReader({"src/cache.py": current_cache_source})
extra = reader.read(
    query,
    "\n".join(hit.content for hit in search_hits),
    {"src/cache.py": {1, 2, 3}},
    token_count=lambda text: len(tokenizer.encode(text).ids),
    max_tokens=256,
)
if extra is not None:
    # 将这段文字交给模型，把窗口里的行加入本次可编辑的范围。
    context.append(extra.text)
~~~

`extra.reason` 可取 `query`、`history_path`、`history_symbol`。如果缺少匹配或连一行都超预算，返回 `None`。同名符号需要路径消歧；失效路径回退到问题本身。调用方负责选择允许读取的快照和文件，并提供实际解题模型的 token 计数函数。没有仓库副本的 HTTP 记忆服务仍然只交付历史证据。

同一份源码快照可复用一个读取器。仓库版本或未提交的源码内容改变后要重建索引。解题器在授予编辑权限之前，应核对该路径和这些行仍与 `extra.lines` 逐字相同；仓内回放入口已经执行此项检查。

### 在比赛接口预演历史证据链

用比赛原命令追加 `--candidate-chain` 即可通过普通 `POST /add`、`POST /search` 验收候选。请求 JSON 不变。新选项与 `DMSA_FROZEN_POLICY` 互斥；正式部署继续由通过门禁的冻结策略决定。通过 Python 配置 `SearchPolicy(history_chain=1)` 可看单入口对照，`2` 返回整条链，`0` 沿用原有装包。服务从该用户和仓库的已写入历史取出处，支持按写入版本查询。

第一条可交付证据的内容可带有如下前缀。每个 `@` 后是原始切片 ID。缺少来源的项写为 `missing`，很小的返回预算优先保住原文。检查结果描述历史补丁当时的验证。

~~~text
[history-chain]
entry=p/api.py::wrapper @<原文 ID>
implementation=p/impl.py::total @<原文 ID>
patch_check=tests/p/test_impl.py::test_total PASSED @<原文 ID>
~~~

本地解题器可用 `SourceReader.read(..., target=("p/impl.py", "total"), token_count=count)` 将补读限定到当前文件的指定定义。如果符号已消失、有歧义、目标行全已展示或预算不足，返回 `None`。

`SourceReader.target_status((path, symbol), shown)` 在当前快照中返回 `missing`（无定义或同名有歧义）、`already_shown`（目标行都已展示）或 `unseen`。本地补读器最多返回两个有出处的未读窗口，优先后端与已通过的历史测试，然后是入口。测试正文只从父版本读取，只读。三个位置均无出处时，可按原题做一次补读。

启用 `observation_weight` 后，撤回可引用返回的完整 64 位来源编号，或同时给出 `metric`、全部条件和 `expected`，可再给 `actual`。检索按同一会话和可见版本解析；模糊撤回保留历史，明确说“撤回上一条”才按最近观测处理。否认曾撤回会保留原证据。

### 用历史源码给跨文件调用标出处

采集端持有同一 Git 提交的原文时，可向普通 Add 写入静态调用观测。下面的 `commit_sha` 是完整提交号，`files` 是仓内相对 Python 路径到该提交正文的映射。只把确实读取过的文件放进去。Search 不访问 Git 或用户工作目录。

~~~python
from dmsa.memory import SourceMessage, snapshot_witnesses

receipts = snapshot_witnesses(commit_sha, files)
if receipts:
    memory.add(request_id, user_id, session_id,
               [SourceMessage("tool", receipt) for receipt in receipts], repo=repo)
~~~

HTTP 客户端可将同一批字符串放入 `POST /add` 的 tool 消息。使用已有的 `--candidate-chain` 或 `history_chain=2` 搜索时，题面点名入口且命中该观测，`static_source` 给出历史提交号、调用行和目标定义行，两端的 `@id` 指向同一条原文。它表达该版本的静态调用关系。服务校验记录的格式与导入关系，Git 内容的来源由采集端负责。

旧版本实测通过的用例可写为两行 tool 消息，第一行是 `[historical-pytest rev=<完整提交号>]`，第二行是 `tests/test_x.py::test_rounding PASSED`。若 pytest 收集的是继承的方法，可加第三行 `definition=tests/__init__.py::SharedTests.test_rounding`。当题目与用例有共同词、且缺少直接验证补丁的用例时，Search 可返回独立的 `historical_test`。它只证明旧测试在所记版本通过。读取端在父版本重新解析定义；`SourceReader.read(..., target=(path, symbol), prefer_complete=True)` 优先返回预算放得下、尚未展示的完整函数，包括函数内部的测试辅助类。

### 用当前测试的执行行约束补读

持有源码的调用方可以传入同一快照中已执行的行号。路径相对于快照根目录，行号从 1 开始。

~~~python
reader = SourceReader({"pkg/backend.py": "def lookup(key):\n    return store[key]"})
hit = reader.read("store", "", {}, executed_lines={"pkg/backend.py": {2}},
                  token_count=count_tokens, max_tokens=256)
~~~

只有已执行且尚未展示的行可以成为命中点。返回值仍是连续的原文，可以带同一函数内的上下文。空观测、位置不在快照里或已经展示时可以返回 `None`。如果调用方同时给出 `target=(path, symbol)`，读取器还会核对定义并把命中限制在这个函数中。HTTP 服务提供历史指针，重放旧测试需要调用方持有可运行的当前检出。

### 引用确实执行过指定复制操作的旧测试

持有历史检出的采集器可在 `[historical-pytest rev=…]` 工具消息的最后追加一行。示例表示该测试执行期间调用过标准库浅拷贝，实参类型或基类为 `pkg.Cache`。

~~~text
observed_operations=shallow:copy.copy@pkg.Cache
~~~

多条观测按字符串排序、去重，用逗号连接。深拷贝写作 `deep:copy.deepcopy`。在 `history_chain=2` 下，命中有观测的候选时，明确的复制查询会优先要求操作和对象匹配。成功时，`historical_operation` 和 `historical_test` 引用同一条工具记录。候选中有复制观测却没有相符对象时会返回 `missing`。没有观测字段的旧历史继续按用例名检索。采集在调用方进行，比赛服务只读取已经写入的证据。

### 写入与检索跨版本行为观测

采集器通过普通 `POST /add` 写一条 `role="tool"` 消息。以下是发送者故障的最小例子。每个观测行依次给出输入关系、指标、参照版本的值、待修版本的值。版本号指 Git 提交，探针编号是可执行脚本的 SHA-256。

~~~text
[behavior-replay v1]
subject=sender identity
action=Signal.connect+Signal.send
test=tests/test_signals.py::test_int_sender
probe=e415118fb6e19580408fd369f2b257ca778f779e02d612e5c7532cea1d2c4809
reference=8a6693cf7c985ec67062399143c70aff156a2ed6
current=3f9f1c9dd560588c118d5b5e23bce2e47f8fbf9d
int.equal_distinct callbacks 1 0
object.same callbacks 1 1
~~~

同一用户与仓库使用 `POST /search`，策略 `history_chain=2` 时，返回可容纳的行为摘要及原记录引用。原文可选 `helpers=<旧路径>::<函数> <当前路径>::<函数>`、`example=<输入关系> <实测示例值>` 和 `<输入关系> helper.return value address`。每个被提升的外部变化指标至少需要一个稳定对照。普通症状查询可通过发送者、等值关系、适用类型及通知症状匹配。返回头含 `behavior=`、`test=`、变化值与对照值。相同版本和操作下的第二份佐证可出现为 `corroborating_test=`。同一输入、同一指标的互斥实测显示为 `behavior_conflict=`，并附两份引用。格式不完整、仅命中半份消息或写入晚于查询截止点时，跳过相应回执。

### 从原有测试文件和 pytest 输出查证

按现有 `/add` 消息格式传入 `role="tool"`。工具展示的 Python 测试源码使用已有的 `python path=tests/test_x.py` 代码围栏。符合“复制、修改一侧、检查另一侧”或“同一对变量分别相等且不是同一对象”的直线断言会进入索引。普通 pytest 长格式失败日志需要同时包含单一失败节点、对应文件及行号、源码断言、pytest 展开的断言和失败汇总。仅有通过状态或仅有一段代码时，不会生成实测失败。

`history_chain=2` 下的 Search 可以返回 `historical_expectation=<测试节点> source_message=<来源消息>`，以及带字符偏移的原文；实际失败则使用 `historical_failure=`。同一测试里的断言预期和实测失败独立检索。HTTP 服务无需运行历史代码。RSI 发布报告新增 `noisy_bug_lower`、`noisy_bug_regression_limit`；相应配对样本不足时，`missing_support` 标明缺失的分项。

查询非对称相等或明确交换比较操作数时，`history_chain=2` 可以在普通 `/search` 响应里返回两类来源。测试里有相反方向的两条明确断言时，使用 `historical_expectation=`。当依据来自测试的文档字符串，使用 `historical_test_doc=<pytest 节点> source_message=<消息 ID>`，后接带 `chars=` 偏移的完整原段落。这个标签说明测试作者写了什么。是否运行过该测试由独立回放记录。两个接口都沿用已有请求格式，升级后旧工具消息自动补建索引。

### 由旧测试定位跨文件实现

启用 `history_chain=2` 时，普通 `/search` 可在已选中的测试证据下附带 `historical_dispatch=`、两行 `observed_target=` 以及可选的 `observed_helper=`。调用方须已通过 `/add` 写入同一历史提交的工具回执。服务只检索已写入的数据。

- `dmsa.memory.dispatch_receipts(revision, source_message, node, files, calls, hits)` 供能运行旧测试的工具调用。`calls` 按完整 pytest 参数节点记录四元组（调用文件、调用行、目的文件、限定方法名），`hits` 按同一组节点记录各文件的实测行。调用方先确认所有参数完整通过，再将返回的字符串逐条以 `role="tool"` 发送到 Add。原测试消息及回执须属于同一用户、仓库和以提交哈希命名的会话。
- `read_dispatch(..., token_count=..., prefer_helper=False)` 用完整的 Search 返回头、调用方的提交哈希、源码和已展示行核对位置。确认另一文件尚未展示时，返回一个 `SourceRead`；选择 `prefer_helper=True` 则查找实测辅助方法。条件不足返回 `None`。
- `read_dispatch_branches(evidence, revision, files, shown, token_count=..., max_tokens=256)` 返回最多两个 `SourceRead`，共享总预算。选择依据是互斥分支中同一方法接收了不同参数。条件不足返回空元组。

### 用历史检查守住候选补丁

`invariant_baseline(source, node, revision, recipe, runs)` 接收旧测试消息 ID、pytest 节点、提交哈希、检查配方的 SHA-256，以及至少两次独立运行的 `{检查名: bool}`。调用方负责完整运行配方。两次结果一致且至少有一项通过时，返回 `InvariantBaseline`。把 `record.encode()` 作为同提交会话的一条 tool 消息送给 `/add`。检查名只接受字母、数字、下划线、连字符和点，长度上限 160。

`history_chain=2` 的普通 `/search` 可在原测试后交付 `historical_invariants=`。父版有失败时，`parent_failed_check=` 给出一个可重放的场景。找到操作和检查相同的通过样本时，`parent_passed_control=` 给出对照。完整头部还包含配方、基线、提交和回执 ID。运行器按这些字段核对本地已注册的检查程序，保留逐项父版记录供重放。

`invariant_delta(record, recipe, parent, runs)` 返回两个按名称排序的元组，依次列出原先通过而现在失败的项、原先失败而现在通过的项。调换配方、缺项或复测不一致会抛出 `DMSAError`。保护已有行为时拒绝有退步的补丁。若还要证明修复有进展，可额外要求第二个元组非空。

### 从回执取回可读的失败样例

`invariant_examples(record, observations)` 接受至少两次独立运行。每次都是完整的 `{检查名: (输入文本, 期望文本, 实测文本)}`，调用方使用一致的值编码。函数核对逐项真值与原基线指纹，只把指定的失败样例和通过对照编码成一条短消息。把原基线及这条消息分别以 tool 角色送入同一提交会话的 `/add`。历史输入输出可由工具执行可信配方后提供。

启用 `history_chain=2` 后，普通 `/search` 可在原测试引文旁返回 `parent_failure_example=`、可选的 `parent_control_example=` 与明细出处。当两份可见明细互相矛盾时，搜索仅交付能独立核实的基线。旧库首次打开时补建同名序列断言的索引。

`invariant_witness(record, recipe, parent, runs)` 返回状态、失败检查名和对照检查名。有原通过项丢失时返回 `regressed`；父版指定的失败项继续失败时返回 `unresolved`；守住原通过项且修复了指定项时返回 `verified`。缺项、基线指纹不符或重复运行结果不一致会抛出 `DMSAError`。独立目标测试另行判分。

启用 `history_chain=2` 时，序列类测试的历史引文可附带 `historical_preserve=chars=… assert …`。它引用前文同一个 `source_message`，只在 Search 同时获得对应父版失败明细时交付。引用来自原测试文本，调用方仍按本地测试结果判断候选补丁。

### 实验性记忆适用性

`SearchPolicy(applicability=1)` 在证据装包时启用适用性检查。默认值 `0`
沿用现有策略。实验策略以写入请求为单位核对已召回的来源切片。结构化观测可用
`metric=writer mode=rollback expected=clean actual=dirty` 表达组件、条件和失败现象。
同条件、同期望值且先失败后通过的工具记录可支持这条历史经验，后续可比结果
如果再次失败，先前的通过记录即失效。缓存隔离场景也支持自然语言触发条件，
并要求工具报告对应隔离检查的最后可见结果为通过。条件不足或冲突时，
输出带历史来源的诊断提示。无法识别结构化条件或已支持场景的记忆仍按原策略装包。
