# Coding Memory API：HTTP、Python 与控制台

[查看从源码生成的路由、请求字段和策略默认值](reference.md)。

集成模式见 [DMSA + RSI](../architecture/integrated-rsi.md)。`create_app(memory, api_key, rsi=None)`
可注入 `IntegratedRSI(memory, models=False)`。进入 RSI 检索分支时 `/search` 额外返回 `trace_id`；
认证 `/feedback` 保存标签并自动提案、回放和门禁激活；`/rsi/evolve` 可重试，
`/rsi/rollback` 只接受当前 scope 已保存版本。模型开关不影响固定门禁。

接入步骤与 Python 最小实验见 [Agent 接入](../guides/connect.md)。

## 跨场景条件修订（Python 可选实验） { #domain-revisions }

用 `memory.conditions(user_id, domain, repo="")` 打开独立领域视图。复用原有 SQLite 连接、用户与仓库隔离、写锁和分区版本。字段提名、核准和修订会推进分区版本。领域事实只在此视图查询，不自动混入普通检索或 HTTP 结果。下例使用临时库，不调用模型。

```python
from dmsa.memory import Change, CodingMemory, DomainField, Grant, Interval, Probe

memory = CodingMemory(":memory:")
d = memory.conditions("alice", "差旅", repo="公司甲")
for name, kind in [("地区", "enum"), ("岗位", "enum"), ("日期", "date")]:
    d.propose(DomainField(name, kind, name), source="字段说明")
    d.approve(name, evidence="已核对定义")

east = {"地区": "华东"}
unit = "元/人晚"
a = Change("制度甲", "住宿上限", "500", "原件A", east, unit=unit)
allow_a = Grant("制度甲", "住宿上限", "add", east, "审批A", unit=unit)
plan = d.preview("A", a, allow_a)
base = d.add("A", a, allow_a, expected_revision=plan.before)

where = {"日期": Interval("2026-04-01", "2026-05-01"), "岗位": "现场工程师"}
b = Change("制度甲", "住宿上限", "650", "通知B", where, "replace", unit=unit)
allow_b = Grant("制度甲", "住宿上限", "replace", east, "审批B", unit=unit)
q = {**east, "日期": "2026-04-10", "岗位": "现场工程师"}
admin = {**q, "岗位": "行政"}
checks = (Probe(q, ("650",)), Probe(admin), Probe({**q, "地区": "华北"}, ()))
plan = d.preview("B", b, allow_b, probes=checks)
assert plan.target == "A" and plan.action == "except"
d.add("B", b, allow_b, expected_revision=plan.before, probes=checks)
assert d.search("制度甲", "住宿上限", q, unit=unit).values == ("650",)
assert d.search("制度甲", "住宿上限", admin, unit=unit).values == ("500",)
assert d.search("制度甲", "住宿上限", q, unit=unit, known_rev=base.revision).values == ("500",)
memory.close()
```

**两种接入方式**

- 已有审核记录时，调用 `d.bind(Change("T1", "测试", "通过", "r1", {}))`。以相同的用户、仓库、领域打开视图，`r1` 为原始 Add 请求编号。它从 AdaptiveSchema 中取同一主体的已审核等值条件，返回带版本的提案。查询键使用 `"@" + field_id`。跨消息、混合证据角色、未决、非等值或停用字段会拒绝绑定。审核版本变化后须重新绑定。已提交的事实保留原编号。
- 直接输入文本时，可从 `dmsa.memory` 导入 `local_condition_writer`，调用 `d.extract(text, source="原件编号", complete=local_condition_writer("qwen3:8b"))`。本机需已运行 Ollama 并安装模型。此函数依次扫描条件、绑定事实、编译单项提案，最多接收 1,200 字符。也可注入接收任务说明和正文、返回 JSON 字符串的函数，函数将收到所选材料及本领域核准的字段定义。失败时不写事实。提案中的主体、属性、动作和日期仍要核对。指代“本次”时，应用要补足稳定的任务编号。

| 操作 | 边界 |
| --- | --- |
| `propose`、`fields(pending=True)`、`approve` | 管理本视图的具名字段。相同名称不允许原地改义。核准别名用 `alias_of` 指定正式字段，要求含义、用途、类型、单位一致。用 `fields(known_rev=...)` 回看已核准定义 |
| `Change.where`、`Grant.where` | 字符串表示一个值，元组表示多选，`Interval` 左闭右开。支持枚举、十进制数、点分版本号、ISO 日期。各维度同时满足。`{}` 明确不限，`None` 表示缺证并拒绝写入。授权由可信应用独立核实后传入，程序不验证外部签字或签发身份 |
| `preview`、`add` | 请求编号在分区和领域内唯一。预演只读，返回动作、目标、交集、版本与检查数。提交时传相同检查及预演版本，事务内重算。幂等重试返回原回执。并发版本过期、范围冲突或检查失败抛出 `CodingMemoryConflictError`，无效输入抛出 `CodingMemoryValidationError` |
| `Probe(context, expected)` | 省略预期表示保护原结果与来源，空元组要求无记录，其余元组要求确定的值集合。自动抽样的边界只来自已知字段，独立检查负责发现漏提限制 |
| `search` | `status` 为 certain、conditional、absent 或 conflict。`facts` 含原件编号、批准依据、条件与目标，`missing` 给出缺失维度。conditional 的值只代表可能分支。查询日期通过已注册的日期维度传入，历史版本另传 `known_rev` |
| 新增与更正 | `intent="add"` 新增。多值属性每个成员各写一条并固定 `multiple=True`。`replace` 只接受唯一目标或指定 `target`，窄范围自动生成例外。重叠修订无法安全消解时拒绝，需拆分范围 |
| 撤回与删除 | `retract` 或 `delete` 要求空值、精确目标请求编号和相同目标的独立授权。撤回保留历史。删除仅允许全范围且没有后继引用的领域事实，清除该事实的值与来源，保留防重放记录及必要的撤回标记。不会清理普通 Add 的原件、外部附件或备份。显式删除整个记忆分区时连同领域表数据一起清理 |

## 项目状态实验 { #task-state }

普通请求不变。在 HTTP `POST /search` 的 `options` 中只填 `"task_state"`，可按字段取回当前状态。这个纯文本视图独立于 01–05 的实验默认值，沿用已启用的证据检查。它不调用生成模型、不写新记忆、不生成 RSI 反馈轨迹。

依次发两次 `POST /add`，每行是一个独立请求体。换一个全新分区可避免混入旧记录。

```json
{"request_id":"a","user_id":"trial","session_id":"s1","messages":[{"role":"user","content":"星帆项目周五发布，必须先通过回归测试。"}]}
```

```json
{"request_id":"b","user_id":"trial","session_id":"s2","messages":[{"role":"user","content":"星帆项目的发布日改成周三，其他要求不变。"}]}
```

然后发一次 `POST /search`。

```json
{"user_id":"trial","query":"星帆项目的上线清单","options":["task_state"],"top_k":5}
```

读取 `data` 每项的 `field` 和 `value`，本例为日期“周三”和要求“通过回归测试”。`content` 是原句片段，`id` 是来源切片，`start` 到 `end` 是切片内字符位置，包含起点不含终点。多个字段可以共用一个来源，按来源和区间识别。固定 `score=1` 仅表示规则命中。

| 状态 | 调用方的做法 |
| --- | --- |
| `certain` | 已识别且所问字段值唯一，仍需另查执行条件是否满足 |
| `partial`、`uncertain` | 部分或全部所问字段尚不确定。`state.check` 列待核实字段，`state.missing` 是其中缺少记录的部分。其余待核实字段存在分歧 |
| `unavailable`、`incomplete`、`unparsed` | 没有可交付记录、原件不完整或无法解析。保留空结果 |
| `insufficient_budget` | 所有确定字段放不下。提高返回上限或只问一个字段 |

只处理明确写出同一项目名称的用户消息。支持上述中文周几发布、必须先做某事及“蓝鲸项目：地点=东厅，负责人=陈晨。”一类显式字段。更正用“改为”“改成”“更正为”等明确措辞。普通陈述不同值并列。同一字段只保留一个确定值，无法推断多值并列、隐含指代或相对日期。仅有“其他要求不变”时，缺失的发布前提会标为待核实。

请求须明确一个项目，查询最多 512 字符，不混用图片或其他选项。可用 `known_at_revision` 回看某次写入后已知的内容。记录按写入顺序解析，`valid_at` 作用于底层可见性核对，不解析通知中嵌入的业务时间段。每次至多核对同项目 240 个切片，并遵守更低的候选上限。对同名片段、超限或分块消息可能保守留空。

### 原件、转发和撤回 { #task-lineage }

仍用普通 `POST /add` 和 `POST /search`。在新分区按顺序写入下面五条用户消息，每次更换请求编号。每写一条就用下面的请求查询一次。标记放在项目名之后。

| 用户消息 | 当前北厅原件数 | 有效转发数 |
| --- | --- | --- |
| 青岚项目【原件 A】地点=北厅。 | 1 | 0 |
| 青岚项目【转发 B 自 A】 | 1 | 1 |
| 青岚项目【转发 C 自 B】 | 1 | 2 |
| 青岚项目【原件 D】地点=北厅。 | 2 | 2 |
| 青岚项目【撤回 A】 | 1 | 0 |

```json
{"user_id":"lineage-trial","query":"青岚项目的地点","options":["task_state"],"top_k":5}
```

含有效原件声明的返回字段增加 `lineage`。其中 `declared_originals` 计仍支持该值的原件编号，`forwards` 计有效转发，`unmarked` 计同值的未标记录。没有有效原件声明时省略这个对象，调用方不能把缺省当作一份已验证的批准。原句和位置取自代表记录。编号只说明用户声明的引用关系，不校验身份，不能代替授权。

- 编号在该项目和分区内唯一，使用 1 至 40 个英文字母、数字、下划线或短横线，区分大小写。转发只能引用先前可用的原件或转发。允许省略正文，附正文时解析出的字段和值需与原件顺序一致。转发不会重复执行更正。
- 撤回转发只切断它和下游分支。撤回原件去掉该原件的支持以及依赖它的转发，其他原件仍有效。撤回更正不会自动恢复旧值。缺少上游、编号冲突或内容对不上时返回 `unparsed`。消息先经过常规写入去重，完全相同的重试不增加支持。
- 当前查询可复用同实例内最近八个项目的字段位置和摘要。每次仍读取原文并检查可见性。顺序、切片编号或内容变化导致旧前缀不匹配时重新计算。指定历史版本时单独重建。进度不跨实例和重启，仍适用 240 个切片上限。这个实验不会调整普通检索的排序或信任值。

## HTTP 服务与认证

`from dmsa.mcp_server.http import create_app` 提供无认证 `GET
/health` 与受认证 `POST /add`、`POST /search`、`GET /status`、`GET /metrics`。
认证接受 Bearer、Token 或
`X-Api-Key`。调用方注入的 CodingMemory 归调用方管理；HTTP CLI 管理自己的实例。
消息 `content` 和搜索 `query` 可为字符串，或由文本与内联图片组成的 parts。远程图片地址不支持。
搜索由 `user_id` 和可选 `repo` 分区，`options` 接受字符串列表，当前不参与选路。`/v1/runs` 尚未实现。

`GET /status?scope=<id>` 复用 stdio 的 `status_payload`，额外补 `uptime_seconds`、
`embedding.{enabled,fingerprint}` 与 `vector_index`（`sqlite` 或 `qdrant`），用来回答
"配置到底生效了吗"；`GET /metrics` 返回本进程的 `get_registry().export()` 快照加
`uptime_seconds`。两者都不含凭据、请求原文或模型响应。指标随进程重启清零。

安装 `.[http]` 后 `dmsa-memory-http --profile sparse-dev` 运行离线稀疏开发
模式。`competition` profile 要求显式 endpoint、embedding key 与
支持的模型名（见[部署](../guides/deployment.md)），缺失模型不使用隐式默认值。随附固定 PMD 源码包支持
独立 checkout 和 Docker 部署，见[部署说明](../guides/deployment.md)。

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

PMD 从仓库随附的固定 Apache-2.0 源码发行包安装，参见[分发说明](../guides/deployment.md)。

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
代码结构行数，设为 `0` 关闭；`SearchPolicy.relation_window`（默认 `0`，需手动开启，范围 `[0, 20]`）开启后
会按 `code_relations`（`defines_symbol` / `touches_file` / `validates_test` /
`calls_symbol` / `returns_from` / `imports_module`）对已选证据做一次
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

### 领域自适应条件表示（Python 可选实验） { #adaptive-schema }

使用已安装模型的本机 Ollama，或传入接受提示词、返回 JSON 数组字符串的函数。仅在显式调用 `discover` 时将所选用户消息和领域交给该函数。下面的两段代码在同一个 Python 会话中运行。

```python
from dmsa.memory import AdaptiveSchema, CodingMemory, SourceMessage, local_extractor

m = CodingMemory(":memory:")  # 持久化时换成数据库路径
text = "测试 T1 使用 Python 3.12，在 Windows 11 下通过。"
m.add("r1", "alice", "s1", [SourceMessage("user", text, 1797500000)])
a = AdaptiveSchema(m, "alice", "软件测试")
rows = a.discover("r1", local_extractor("qwen3:8b"), ordinal=0)
for row in rows:
    print(a.preview(row["id"]))
```

先核对每条候选的原句、对象、用途、单位和类型。以下仅针对空注册表和上面的固定材料，演示核对后分别建字段。模型可能漏提或给出不同的名称，未确认时不要发布。

```python
expected = {"3.12": "version", "Windows 11": "enum"}
if len(rows) == 2 and {r["value"]: r["kind"] for r in rows} == expected:
    context = {}
    for r in rows:
        plan = a.preview(r["id"])
        if input(f"核对 {plan}，输入 yes 新建字段：") != "yes":
            break
        event = a.publish(r["id"], version=plan["version"], reason="已核对 T1 原文")
        context[event["field"]] = r["value"]
    else:
        print(a.evaluate(rows[0]["id"], context))
m.close()
```

| 操作 | 约定 |
| --- | --- |
| `AdaptiveSchema(m, user_id, domain, repo="")` | 用户和仓库须与 Add 一致。领域内独立审核，事件保存在同一 SQLite 库，删除整个记忆分区时一同清理 |
| `discover(request_id, generate, ordinal=0)` | 序号从零开始。输出每项含字符串 subject、name、meaning、role、kind、unit、op、state、value、quote。角色 observed 或 declared，类型 enum、number、version、date。限定值必须出现在逐字引文里。其他状态填空值。校验失败整批拒绝 |
| `catalog(as_of=None)`、`preview(candidate, embedder=None)` | 查看版本、定义、别名、未决项与冲突。可选嵌入器接收字段名称和定义。相似度只排序，不自动核准 |
| `publish(candidate, version=…, reason=…, target=…, witness=…)` | 不传目标则新建，传入已有编号则复用或增加别名。传入一对经核实可独立变化的同类型值作为反例。返回 blocked 时只记拒绝依据。重新绑定只移动该候选。每次操作后重读版本 |
| `reject(candidate, version=…, reason=…)`、`retire(field, version=…, reason=…)` | 排除错误提名或停用整个字段。用 history() 查事件，用 as_of 回看旧版本。版本属于字段事件，不能代替原消息版本 |
| `search(field, actual=…, subject=…, as_of=…)` | 返回该字段每条记录及 match。按定义单位传入字符串，不自动转换单位。eq、ge、gt、le、lt 分别比较相等、不小于、大于、不大于、小于。枚举只支持相等 |
| `evaluate(candidate, context, as_of=…)` | context 将核准的字段编号映射到字符串值。只合取同消息、同对象、同角色的条件。bound 按值判断，any 明确不限，na 跳过，unknown 未知。冲突返回 False，证据不足返回 None。True 仅说明条件匹配 |

本接口不改变普通 Add、Search 或 HTTP 行为。模型不会自动获准修改记忆。版本字符串仅支持点分非负整数，日期为 YYYY-MM-DD。每次按分区回放事件，尚未验证大库性能。

## CodingMemory 扩展能力

以下能力与 [Coding Memory 扩展能力](../algorithms/coding-memory-extensions.md) 一一对应，
全部是工程增强，不构成论文结论，也不声称提升编码任务成功率。

### 写入门控与遗忘

`CodingMemory.add_guarded(request_id, user_id, session_id, messages, policy=None, repo="",
author="")` 返回 `AdmissionResult(revision, decision, degraded="")`；`AdmissionDecision` 带
`admitted` / `reason` / `novelty` / `duplicate_of` / `rival_author`。判定原因只有 `novel`（正常写入）、
`idempotent`（幂等重试，返回原 revision）、`empty_content`（拒绝）、
`transient_noise`（全部内容都是命令/调试输出且无路径、符号、测试引用与文件名锚点，拒绝；
短句还须带瞬态标记如「刚才/ping/now」，长文本须至少 60% 非空行是调试行）、
`redundant`（同作者近似重复，拒绝）与 `conflict_candidate`（跨作者近似重复，保留并登记
写冲突）。近似重复除词集 Jaccard 外还包括跨语言/跨表述重复：一边中文为主、另一边 ASCII
为主，数字/路径字面量签名一致，且较少一侧归一化（去大小写与 `_`/`-` 差异）的硬锚点
（含大写、数字或下划线的标识符，至少 2 个）是另一侧的子集时判为重复；同语言换述不在
零依赖判重范围。`CodingMemory.add(...)` 语义不变，仍返回 scope revision。门控阈值由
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
返回全部条目的信任度与观测计数、`states(user_id, chunk_ids, repo="")` 返回切片 ID 到条目
状态（`neutral` / `trusted` / `disputed` / `evicted`）的映射、`record_verdict(user_id,
chunk_ids, repo="", *, confirmed, contradicted, verified)` 按反馈或任务结果更新计数、
`forget(user_id, repo="", *, floor=0.1, min_age_days=30)` 淘汰长期未使用且低信任的条目、
`restore(user_id, chunk_ids, repo="")` 取消淘汰标记。淘汰只打标记不删原文，原文仍可按 ID
追溯。**已知限制**：淘汰标记是单个可变开关（`memory_stats.evicted`），检索按当前值过滤、
不按时序坐标回看——`forget` / `restore` 会改变早于该动作的 as-of 查询结果。门控另有一处已知限制：只含 assistant 消息、
正文与既有切片近似重复的写入按 `redundant` 拒绝，即使它带着新的验证回执（例如撤销后的
重试）；带测试名的 `tool` 消息会豁免。

`dmsa.memory.MemoryStat` 是单条目观测统计，信任度由计数在读取时推导（基线 `0.5`，
确认 `+0.15`、反驳 `-0.1`、验证 `+0.05`，夹在 `[0.02, 1.0]`，再按 30 天半衰期衰减），
`to_dict()` 同时给出 `trust` 与 `state`。`state` 把观测计数归类成条目状态：淘汰 > 争议 >
可信 > 中性；连续反驳不少于 2 次且超过正向证据才判为 `disputed`，单次反驳只降排序乘子、
不改变状态。状态进入四条决策路径：争议条目不进证据装包（原文仍可按 ID 追溯）、不参与
合并与迁移的来源（被反复反驳的经验不借派生条目升格）、与低信任条目一样可被 `forget`
淘汰（争议本身就是淘汰信号，不受 `floor` 保护，但仍受 `min_age_days` 门槛约束）、
冲突列表附带双方状态供仲裁参考。`SearchPolicy.trust_weight`（默认 `0.02`，范围 `[0, 1]`）
控制信任度以乘子形式进入排序的幅度；从 `0.02` 起步的配对回放见
`benchmarks/coding/trust_replay.py`（合成语料只证明机制可判别，默认值保持 `0.02`，
需手动开启更大权重）。

`dmsa.gradient.attribution` 提供条目级因果归因：`attribute_feedback` /
`attribute_task` 只消费 Agent 明示的信号，失败类型只有 `coarse_chunk`、
`identifier_confusion`、`stale_evidence` 才反驳召回条目；`attribute_trace_feedback` 与
`attribute_trace_task` 按轨迹的仓库子域定位分区后写入统计。两者已接进
`RetrievalFeedbackStore.feedback_with_attribution(...)` 与
`IntegratedRSI.record_task_result(...)`。

### 条件化证据交付（规则版，2026-12-13）

`dmsa.gradient.conditional_delivery.plan_delivery(units, task_conditions=(), repeat_failures=0,
conflict_detected=False)` 是 §4.2 的可关闭规则版：纯规则引擎，不触库、默认不接入检索
主路径。输入是 `EvidenceUnit` 交付视图（`EvidenceUnit.from_hit` 可从检索命中解析结局与
检查节点），输出 `DeliveryPlan`：`minimal`（同源去重、按「结论→排除性检查→条件来源」
截断的最小证据集；去重先按条件对齐分桶、再在桶内按内容摘要进行，交付结果与
输入顺序无关（同一修法、条件各不相同的卡不互相顶掉））、`conditional_unknown`
与 `missing_conditions`（带条件的卡缺任务取值或取值相反时标记未知、暂缓推荐）、
`recheck_requests`（重复失败 ≥2 / 新旧冲突 / 缺前提三种卡住信号各产出一条补读
建议，只记录不取数）、`suppressed_ids`（已被否定的证据，不再重复投喂）。
`ContributionLedger` 按「检索到 → 进入提示 → 检查被执行 → 最终通过」
记录每条证据的最远到达阶段，只记录不估计因果贡献；`solver_delivery.delivery_text`
的台账按实际渲染区间记账（截断后起点在文本内才算进入提示，不做内容前缀匹配）。
带 `conditional-rule-v0` 版本号，供离线评测决定哪些规则值得保留。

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

### 代码结构关系推断

`coding.code_structure.extract_structure(text)` 返回 `StructureEdge`（`source` / `kind` /
`target`）元组：`kind` 为 `calls`（调用图：函数 → 被调名字链）、`flows`（数据流：返回值
来源符号 → 函数）、`imports`（跨文件依赖：导入模块）。纯静态语法推断（`ast`），动态目标
不追踪，解析失败返回空；单段文本最多 32 条。写入路径自动把结构边落到 `code_relations`
（`calls_symbol` / `returns_from` / `imports_module`），无需调用方额外操作。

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
冲突列表载荷（`dmsa_coding_memory_conflicts` 与控制台共用）在每条冲突上附带 `states`
（双方 chunk ID → 条目状态），仲裁方能先看到哪一侧已被反复反驳。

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
规则与规则组，`transferable` 表示是否可跨仓库迁移。2026-12-12 起
`dmsa.memory.coding.rule_support` 提供规则的独立支持记账与目标仓验证状态：
`classify_support(slices)` 按内容摘要区分独立成功与转载重复（同源重复不算多次独立
支持），`record_rule_support` / `verify_rule` / `record_counterexample` 维护目标仓
`rule_verification` 生命周期（unverified → verified；条件相反的反例转 contradicted
并阻断晋升，`verify_rule` 拒绝静默翻案），`promotion_status` 只有「≥2 条独立支持 +
目标仓已验证」返回 `ready`。全部尝试失败的会话会保留 `outcome=failed_attempt` 的
失败尝试卡（附症状、修改与失败现象，不登记 `episode_versions`，永不进入已验证修法
列表，仅用于检索提醒复核）。

2026-12-13 起派生条目跟随来源状态：合并与迁移只在写入时剔除失效来源，来源在派生条目
写入**之后**才被淘汰或判为争议时，派生规则此前照常进入检索（包括迁到别的仓库的那一份）。
`dmsa.memory.coding.derived_support.unsupported_derived(db, user_id, chunk_ids)` 在检索排序
阶段找出**来源全部**不可用（`evicted` / `disputed`）的派生条目，与被淘汰条目同样不进入
结果；仍有任一来源可用则照常排序，来源恢复后自动回来；非派生条目不受影响。迁移的来源
留在源仓库，按来源所在作用域读取状态。状态取当前值（淘汰标记本身不随时序坐标回看，
见「写入门控与遗忘」）。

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

**时序单位口径**：`SourceMessage.timestamp` 与 `AsOf.timestamp` 一律是 **Unix 秒**，
边界上限 `MAX_UNIX_SECONDS = 32_503_680_000`（公元 3000-01-01），毫秒量级（JS
`Date.now()` 形态）的误传会在 `__post_init__` 直接抛 `CodingMemoryValidationError`
而不是被当成秒写成公元 5 万年的 `created_at`。与之相对，`latency_ms` /
`add_delta_ms` / `search_delta_ms` / `duration_ms` 一律是**毫秒**（由调用方上报，
仅校验非负）。两套口径按字段名后缀区分，不做自动换算。

### 事实层同键撤销与 re-promote

`dmsa.memory.adapters.fact_supersede` 把同键有效性替换扩展到 `temporal_facts` 事实层：
`reconcile_on_insert(...)` 在无界新状态入库后自动撤销冲突旧状态（有界时间窗不参与），
`revoke(db, scope, mid, body, decided_by=..., revision=...)` 显式撤销、
`repromote(...)` 把已撤销事实重新置为活跃（事实不存在时抛 `CodingMemoryValidationError`），
`fact_history(db, scope, subject, relation)` 返回同键全集含已撤销行供审计。撤销不删原文、
决定带 revision 不回溯；被撤销事实不出现在 `fact_hits` 结果里。

`dmsa.memory.adapters.fact_events` 是事实状态决定的只追加账本（2026-12-12 起每次
`set_state` 同步入账）：`append_event(...)` 追加一行（含 `event_seq` 追加顺序、
`decided_revision` 决定版本、`state`、`decided_by` 依据、`actor_kind` 操作者类型
`system`/`explicit`/`backfill`），`fact_state_at(db, scope, mid, body, revision)` 返回
事实在指定写入版本的有效状态（无事件视为活跃），`event_history(...)` 返回全部事件供
审计，`backfill_events_from_status(db)` 把旧库当前状态行回填为 `backfill` 事件（幂等，
不伪造更早历史）。历史查询（`fact_hits` 的 revision 口径）回放不晚于指定版本的最后
一个事件——纠错（如 `repromote`）不再改写过去的回看结果，旧库被覆盖的区间按历史
未知处理（见 `docs/algorithms/coding-memory-extensions.md`）。

`dmsa.memory.adapters.fact_support` 提供派生事实支持边（F2 失效传播）：
`record_support(db, scope, derived_mid, derived_body, supports, strength="strong")` 登记
派生事实到前提事实的支持边（前提/派生都必须已存在于 `temporal_facts`，强度只有
`strong` / `weak`），`recompute(db, scope, mid, body, decided_by=..., revision=...)`
显式重算。前提撤销/恢复自动传播：仍有落地支持 → `recomputed`（照常返回），强依赖且
无落地支持 → `stale`（查询剔除），仅弱依赖 → `uncertain`（保留不升级）；显式 `revoked`
不被传播覆盖。

`dmsa.memory.kernel.observation_lifecycle` 把同键撤销扩展到条件观测层：
`record_observation(db, scope, session, mid, revision, obs)` 在观测入库时双向归位同键
（键=`(session, metric, 条件集合)`，冲突=判定相反）：撤销判定相反的旧观测，若判定相反的
更新观测已在场则撤销自己（终态与写入顺序无关）；同 revision 并列矛盾保留出处。
`revoke_observation(...)` / `repromote_observation(...)` 显式撤销与恢复
（观测不存在时抛 `CodingMemoryValidationError`），`observation_history(...)` 返回同键
全集含已撤销行供审计。撤销不删原文（原文在消息里）、决定带 revision 不回溯；已撤销
观测不参与 `condition_notes` 条件配对，时间旅行查询按决定序号过滤。言语撤回
（「撤回上一条报告」）仍由查询期处理，不落状态行。2026-12-12 起每次决定同时追加到
`observation_status_events` 只追加事件表（`dmsa.memory.kernel.observation_events`：
`observation_state_at(...)` 按版本回放状态、`event_history(...)` 审计、
`backfill_events_from_status(...)` 旧库回填），`revoked_keys` 改按事件回放——撤销后再
恢复不会把撤销前版本的 as-of 查询改写回来。

`CodingMemory.search_as_of(query, user_id, top_k, as_of, policy=None, repo="")` 返回
`TemporalResult`（`query` / `hits` / `as_of` / `scope_revision`）。过滤在 SQL 层完成，
所有召回通道统一生效；`scope_revision` 给出作用域当前的写入序号。普通
`CodingMemory.search(...)` 的行为不变。

### 证据状态层：统一有效性判定与失效传播（2026-12-14）

`dmsa.memory` 导出 `SupportState`（`supported` 有效 / `pending` 待补 / `disputed` 争议 /
`withdrawn` 撤销）、`SupportContext`、`SupportVerdict`、`SupportNode`（即
`dmsa.memory.kernel.support_nodes.Node`）、`SupportError` 与
`resolve_support(db, context, nodes) -> dict[str, SupportVerdict]`。每个断言或片段在该上下文
下的结论只有一个来源，通用检索、证据装包、事实视图、历史回看、派生条目与下面的公共方法
共用它。

- 节点用规范 ID 指称，字段间 U+001F：`SupportNode.fact(scope, mid, body)`、
  `SupportNode.chunk(scope, chunk_id)`、`SupportNode.line(scope, mid, body)`；`.id` 是规范 ID。
  ID 自带作用域，调用方只能问自己作用域内的节点；
- `SupportContext(scope, valid_at=None, known_rev=None, claims=False, query="")`：`valid_at`
  是事实有效日（空 = 今天，格式不合法抛 `CodingMemoryValidationError`）；`known_rev` 是已知
  版本上限（空 = 不限制）；`claims` 为真时读取方向 01 的可见断言；`query` 给出查询原文时
  按它的条件语境（如「工作日」）判定适用范围，`claims` 随之为真；
- `SupportVerdict(node, state, visible, reason, groups, roots, successors)`：`visible` 为假表示
  对该上下文不可见（不存在、版本尚未到达或不在调用方作用域内）；`reason` 是原因码
  （`superseded` / `revoked` / `outside_validity` / `conflict` / `support_lost` / `contested`
  / `not_known_yet` / `scope` …）；`groups` 是当前完整的依据组（成员为节点 ID），`roots` 是这些
  依据的来源根，`successors` 是取代它的现行断言，三者都只含调用方作用域内的节点；
  `current` 表示能否作现状交付（有效，或带说明的争议）；`to_dict()` 可序列化。

`CodingMemory` 上的五个方法（`dmsa.memory.coding.support_api.SupportApi`）：

| 方法 | 返回 | 说明 |
| --- | --- | --- |
| `resolve_support(user_id, nodes, *, repo="", valid_at=None, known_rev=None, query="")` | `dict[str, SupportVerdict]` | 统一核验 |
| `register_support(user_id, conclusion, premises, *, origin, repo="", root=None, evidence=(), known_rev=None)` | 组号 `str` | 登记一条完整理由（组内全必需）；同一结论登记多组即组间任选；`origin` 取 `"system"` 或 `"explicit"`；`root` 声明这条依赖的来源根（缺省取前提本身，须真实存在于该作用域），与原件同源的转述在原件撤销后不能再单独支撑结论 |
| `decide_support(user_id, node, action, *, repo="", decided_by)` | 事件序号 `int` | `action` 取 `"withdraw"` / `"restore"`；决定占用作用域的一个新版本号（口径与 Add 相同），自该版本起生效，更早的回看不受影响 |
| `sync_support(user_id, repo="", *, force=False)` | `dict` | 把增量索引追到当前坐标：`rebuilt` / `seeds` / `touched` / `changed` / `fresh` / `gone` / `graph_nodes` / `overflow` / `elapsed_ms`（外加 `scope` / `revision` / `day` / `citations`）。默认走账本驱动的增量同步：只重算自身判定可能变了的节点与它的下游（显式决定、事实与事实事件、状态行与属性陈述、切片信任水位、依赖结构变更日志）；没有水位、跨天、`force=True`、账本不足以判断或波及大半个图时整体重算，结果一致。可选能力，读取路径不依赖它 |
| `verify_support_index(user_id, repo="")` | `dict` | 比对增量索引与独立全量重算：`consistent` / `mismatched` / `missing` / `extra` |

入参不合法（跨作用域、节点不存在于该作用域、版本超前、`origin` 取值不对、结论把自己
当成前提）抛 `SupportError`（`DMSAError` 子类）。依赖的来源只有两类：有原件可追溯的显式
引用——使用者消息里独占一行的 `This is because …` / `这是因为 …`，每个子句都要能在本作用域
逐字找到，按 scope 惰性物化（幂等、可重放）——与调用方登记；两段文字相似不构成依赖。

读取路径（`SearchPolicy.support_state` 打开时，默认 0）：闸门核对候选切片**承载的断言行**；
每一行都不是现状 → 整条不交付并让位给后面的候选；只有一部分行过期 → 不删掉其余行，
收窄为剩余现行行的子区间（来源头 `chars=S:E` 同步改写）或就地留一句
`[no longer current: line omitted]`；争议行照常交付、来源头加 `[disputed]`。`CodingMemory.search`
的 `valid_at` 只在该开关打开时参与切片判定（事实层本来就有）。事实视图（HTTP Search 的
事实层）在同一开关下先补入被同键最新取值排除的有效断言，再做有界补位。

**分项开关**（12-14 五个方向，`SearchPolicy` 字段，全部默认 0）：

| 字段 | 环境变量 | 作用 |
| --- | --- | --- |
| `scope_revision` | `DMSA_FEATURE_SCOPE_REVISION` | 01：可见断言进入闸门、事实判定与事实视图（中文断言文法首版；2026-12-15 起英文行经 `dmsa.memory.adapters.claim_english*` 按同一流程解析，写入侧无条件执行，见下文「英文断言文法」）。档位 2 = 规则读路径 + 01 自己的影子回放（需在进程内注册 01 的提案供给器） |
| `support_state` | `DMSA_FEATURE_SUPPORT_STATE` | 05：证据状态闸门与统一核验进入检索路径（档位 1）。档位 2 是留给 05E 影子回放的约定：影子回放不由档位触发，产品写入路径目前也不调用它（见下文「05E 影子实验」） |
| `recheck` | `DMSA_FEATURE_RECHECK` | 02：首轮证据露出线索时做一次只读补查 |
| `evidence_sets` | `DMSA_FEATURE_EVIDENCE_SETS` | 03：候选装不下时按完整证据组合选取 |
| `source_span` | `DMSA_FEATURE_SOURCE_SPAN` | 04：长切片（> 600 字符）定位到与查询相关的区间 |

`support_state` 与 `scope_revision` 严格独立：前者单开不读 01 的任何表，后者单开只按 01 的
可见性生效。`dmsa.memory.kernel.features.load_policy(base=None, environ=None)` 是唯一的
默认策略读入口（`1` / `true` / `yes` / `on` 或档位整数，其他取值抛
`InvalidConfigValueError`）；显式传入的 `SearchPolicy` 不受环境变量影响。HTTP `/status` 的
`features` 字段给出实例实测到的档位。关闭任一开关即恢复原路径；没有新增 HTTP 参数或
MCP 工具，既有 `score` 不变。

**请求内检索实验**可用 `with dmsa.memory.retrieval_trial(protect=True, grouped=True, temporal=True):` 包围一次普通检索。这三个布尔参数依次启用标识符保护、词面组内最高分和时间排序。`segment=True` 在本机已安装 jieba 时增加完整词实验通道。另有 `incremental=True` 试读已安装的 SQLite 双字索引，未就绪自动走旧路径。默认均关闭，退出上下文恢复外层设置。非布尔参数抛出 `InvalidConfigValueError`。用 `capture_search()` 核对排序前、时态调整后、装包后和最终交付的原件次序。实验不会更改已保存项目。

**本地默认配置**集中在 `dmsa.toml`。用 `dmsa.config.config_path()` 查看实际读取的位置。依次查找 `DMSA_CONFIG_FILE`、兼容变量 `DMSA_SWITCHES_FILE`、工作目录的 `dmsa.toml`、源码根目录的 `dmsa.toml`，使用第一份。未指定路径且找不到文件时使用内置默认值。显式路径无效或文件语法错误会抛出 `ConfigError`。`dmsa.config.load_switches()` 只返回两个开关表。

| 配置组 | 生效范围 |
| --- | --- |
| `[memory]` | 本地 MCP、控制台与只读浏览器共用 `database`。MCP 读取 `scope`，本地 MCP 与 HTTP 共用 `rsi`。普通检索和新建 DMSA 横评项目的 `top_k` 为 1 到 20，单次请求显式指定的数量优先。程序性记忆有独立上限。 |
| `[features]` | 五个创新档位和中文双字召回。 |
| `[comparison]` | 横评的向量、混合、精排、抽取和影子实验设置。 |
| `[evaluation]` | 独立评测控制台的工作区、端口、并发、超时和本地模型位置。 |
| `[http]` | 源码启动的 HTTP 服务端口、独立库、策略模式、向量模型和维度。数据库留空时沿用本地库。 |
| `[search]` | 普通记忆库的切片和检索预算。已发布的策略与横评快照单独管理。 |

旧版通用 MCP 的 `[storage]`、`[embedder]`、`[gradient]` 和 `[mcp_server]` 可写在同一份文件中。`load_config()` 为这些配置组保留旧版用户级与系统级默认值。通用 MCP 未设置哈希维度时仍为 64，显式的 `--embedder-dim` 优先。密钥、外部服务地址、权限和容器端口映射留在部署环境。

`[features]` 中五项使用整数 0、1、2，`cjk_bigrams` 使用布尔值。普通记忆库在初始化时读取，`DMSA_FEATURE_*` 可逐项覆盖五个档位。修改后新建实例或重启相应服务。向 `CodingMemory` 直接传入 `policy` 时以该策略为准。

按作用域清理（`CodingMemory.delete_scope`）时一并删除证据状态层的表
（`dmsa.memory.kernel.support_schema.SUPPORT_SCOPE_TABLES`，13 张：`support_groups` /
`support_members` / `support_decisions` / `support_current` / `support_progress` / `support_status` /
`support_provisions` / `support_properties` / `support_roots` / `support_shadow` / `support_edits` /
`fact_support` / `fact_status_events`）以及此前漏登记的
`scope_claims`、`scope_overrides`、`observation_status`、`observation_status_events`、
`rule_verification`、`memory_consolidations`、`memory_transfers`。设计、对照与回放数字见
`docs/algorithms/1214-state.md`。

**部署差异**（只列不改，2026-12-15 按代码核对）：`DMSA_FEATURE_*` 只在 `CodingMemory` 没收到
显式策略时读取；HTTP 入口在三种情况下显式传入检索策略（`DMSA_FROZEN_POLICY`、
`--candidate-chain`、`--profile competition`），此时 `DMSA_FEATURE_*` 不起作用；
`compose.yaml` 的 `environment:` 里没有任何 `DMSA_FEATURE_*`（宿主机的设置不会传进容器）；
没有任何 CLI / HTTP / MCP 入口会注册影子供给器——注册只发生在调用方自己的进程里
（目前只有 `tools/support_shadow_bench.py`）；产品写入路径也不调用 05 的影子回放（01 的影子
钩子另算：`scope_revision >= 2` 时 `WriteService.add` 在提交后调用 01 的 `replay_after_commit`）；
影子与 `DMSA_RSI_*`、`DMSA_DECISION_*` / `DMSA_TEXT_*`、`DMSA_EMBEDDING_*` / `DMSA_VECTOR_URL`
互不读取。

#### 单值属性陈述（`dmsa.memory.kernel.support_property_*`）

事实索引只收几种固定句式；`My passport expires in 2035.` / `My dog is named Bella now.` /
`月费涨到 40 元` 这类**单值属性**陈述进不了 `temporal_facts`。属性层用一张小词表认出它们
（名字、到期、时间、数额四类；可以并列的偏好不收），同一 (主体, 属性) 只保留最新一档取值。

| 函数 | 返回 | 说明 |
| --- | --- | --- |
| `support_property_grammar.property_statement(text)` | `Property \| None` | 一行是单值属性陈述时返回 `Property(subject, relation, value, effective)`：`relation` 取 `name` / `expiry` / `time` / `price`；`effective` 是句首写明的生效日（`From 2025 …` / `自 2026 年 3 月起 …`，没写为空串；写了却认不出是哪一天则整行不认）。主语、取值都已规范化（小写、日期并成 ISO），与事实层同键 |
| `support_properties.index_properties(db, scope, mid, content, revision)` | `int` | 把一条消息里的属性陈述按写入版本与生效日登记进 `support_properties`（扫描显式引用的同一趟里调用，重复扫描幂等），返回登记行数 |
| `support_properties.current_properties(db, scope, subject, relation, day, rev)` | `tuple[CurrentProperty, ...]` | 某 (主体, 属性) 在该有效日、该版本下的全部现行取值（`CurrentProperty(node, value, revision)`）；判定据此区分「取值被后来的陈述换掉」与「同一版本里并列的不同取值」 |

随 `support_state` 生效（只有读取、同步触发扫描时才登记）；关掉开关后这些行不参与判定。

#### 05E 影子实验（`dmsa.memory.kernel.support_proposal` / `support_shadow` / `support_shadow_replay`）

模型只提名依赖组，程序决定可用性；通过的提案只在**临时副本**里生效，正式库不新增依赖边。
**触发点没有接进写入路径**：任务由调用方显式构造（目前只有评测工具），没有任何入口替调用方
选题（哪条结论、给哪些候选前提），内核也不读 `support_state` 档位。

| 函数 | 返回 | 说明 |
| --- | --- | --- |
| `support_shadow.register_proposal_provider(adapter, *, model, prompt_version)` | `None` | 注册提案供给器（进程内、全局一个）。`adapter(task) -> Reply \| None`：收到 `Task`，返回 `Reply(payload, submitted_revision, call_ms=0.0)`；`None` 表示没有回包。`model` / `prompt_version` 记进每条影子记录。memory 层不建客户端、不 import HTTP 或供应商 SDK |
| `support_shadow.clear_proposal_provider()` / `proposal_provider()` | `None` / `Provider \| None` | 撤销注册（撤权、关闭）与查询；撤销后到达的回包一律丢弃 |
| `support_shadow.make_task(scope, conclusion, premises, sources, script, revision, day, watch=())` | `Task` | 由调用方构造一份任务：一个结论、若干候选前提、若干原件、一份回放脚本（每一步撤销哪些前提）。`watch` 是只观察、不交给模型的节点（报告里的波及范围）。传给供给器的 `Task.source` 只有临时编号（`C` / `P1…` / `R1…`）与文字；编号到正式节点的映射（`Task.mapping`）留在程序里 |
| `support_shadow.replay(store, task, *, timeout_s=5.0)` | `dict` | 在写锁之外把任务交给供给器并逐份核对回包，返回一份影子报告（调用方自行决定在什么时机调用，应在提交之后）。`submitted_revision != current_revision` 的迟到回包、作用域已清、供给器已撤、超时，一律丢弃 |
| `support_shadow.shadow_records(db, scope)` | `list[dict]` | 只读：按版本返回 `support_shadow` 表里的记录（`action` 取 `shadow_only` / `reject` / `discard`，`reason`、`call_ms`、`model`、`prompt_version`、`report`） |
| `support_proposal.parse_input(model_input)` / `parse_proposal(payload)` / `validate(source, payload, *, submitted_revision, current_revision)` | `ProposalInput` / `Proposal` / `Verdict` | 纯函数：提案只允许 `conclusion_id` / `groups` / `same_root_pairs` / `evidence_ids` 四个字段；编号必须出自输入白名单；并根后相同的两个支持组、没声明却相互包含的转述、没有自己原件的支持组，一律 `reject` |
| `support_proposal.task_key(scope, revision, source, *, model, prompt_version, day)` | `str` | 任务的身份（同任务同版本同模型幂等） |
| `support_shadow_replay.replay_copy(store, task, proposal)` / `compare(store, task, proposal)` / `score(report, truth)` | `dict` | 在线备份到临时文件后只在副本上登记与回放；`compare` 给出提案波及的节点、多算的节点与回看历史的差异；`score` 的真值由测试端给出，不进入供给器、校验与回放 |

默认关闭：未注册供给器时以上入口是空操作——没有客户端、没有任务、没有派生投影。
`make_task` 在未注册供给器时抛 `SupportError`。

#### 账本驱动的增量同步（`support_seeds` / `support_reverse` / `support_settle`）

| 函数 | 返回 | 说明 |
| --- | --- | --- |
| `support_seeds.plan_changes(db, scope, since, rev, trust_at)` | `Plan` | 从各本账找出自身判定可能变了的节点：`seeds`（图内节点）、`fresh`（新进图、还没有索引行）、`conclusions`（依赖组变了的结论）、`gone`（已不在任何可见组里）、`trusted`（统计有更新的图内切片）、`edited`（结构变过的组号）、`rebuild`（账本不足以判断，需整体重算）。全部按版本范围或水位走索引 |
| `support_reverse.dependents(db, scope, nodes, known_rev)` / `referenced(db, scope, node, known_rev)` / `link_roots(db, scope, group_ids=())` | `set[str]` / `str` / `None` | 下游反查：谁把某个节点当作前提或来源根。`link_roots` 刷新来源根反查表 `support_roots`（不给组号即整表重建），其余只读 |
| `support_settle.settle(graph, affected, stored, outside, reverse)` | `tuple[dict[str, SupportState], dict[str, tuple[str, ...]]]` | 受影响集合内重算到不动点（集合外沿用已存结果），返回每个节点的状态与当前完整的依据组 |

#### 英文断言文法（`dmsa.memory.adapters.claim_english` / `claim_english_dates` / `claim_english_sentences`）

01 的断言抽取按行路由：纯英文的行（含拉丁字母且无汉字）走英文词表，其余走中文词表。
入口 `claim_sentences.parse_claims` 的签名不变。

| 函数 | 返回 | 说明 |
| --- | --- | --- |
| `claim_english.english(text)` | `bool` | 这一行是否按英文解析 |
| `claim_english_sentences.parse_english_claims(content, *, role, default_year, offset=0)` | `list[ScopedClaim]` | 与中文同一套 `ScopedClaim`（主语 / 关系 / 取值 casefold，与事实层同键；`span_start` / `span_end` 是字符区间；`body` 带句末标点）。按子句解析，条件维度按维度覆盖；问句与不确定句降级、不造断言；带日期窗口且被事实抽取器认领的句子留给事实层 |
| `claim_english.extract_guards(text, *, month_from_date)` | `tuple[Guard, bool]` | 英文查询的条件维度（`On weekends …` → `day_class=weekend`）与是否收窄（`narrowing`）；`month_from_date` 为真时不从月份词取月份 |
| `claim_english_dates.extract_date_window(text, default_year)` | `tuple[str, str, bool]` | `(valid_from, valid_to, found)`，左闭右开；认 ISO 区间与单点、`from … to / until / through`、月名 + 日序（含 `May`）、`since …`、时刻；非法日期返回 `("", "", False)` |
| `claim_english.extract_subject(text)` / `extract_relation(text)` / `extract_value(text, relation)` / `signals(text)` / `negated_value(text)` | `str` / `str` / `str` / `dict[str, bool]` / `str` | 与 `claim_patterns` 同名的英文对应物 |

写入侧无条件执行（01 的 `index_claims` 本来就不看开关）：所有配置下英文断言都会写进
`scope_claims`。五个开关全关时检索结果逐点不变；读取侧仍由 `scope_revision` 决定是否使用。

#### 子问题规格的领域词典（`dmsa.memory.kernel.support_spec_lexicon`）

`components(query, dictionary=COMPONENTS) -> tuple[FacetSpec, ...]`：查询问到数额、期限或例外时
把答案成分补成 03 的子问题面；`Component(name, label, cues, marks)` 是一个成分（`cues` 是查询里
的问法，`marks` 是证据正文里的说法），`AMOUNT` / `VALIDITY` / `EXCEPTION` / `COMPONENTS` /
`BRINGS_EXCEPTIONS` 是内置词表。`dmsa.memory.kernel.support_sets.query_specs(query, *, dictionary=True)`
在查询词之后追加这些成分（查询词与成分同名时只留成分）；`dictionary=False` 或传入空序列即关闭，
传入自己的词表即替换。随 `evidence_sets` 生效。

### PMD 式 DAG 视图（经验卡节点化）

`CodingMemory.dag_view(user_id, node_id, hops=2, as_of=None)` 以任一切片或
`[episode]` 经验卡为中心返回 `DagView`（`node` / `parents` / `children` /
`siblings` / `versions` / `edges`）。经验卡是 `memory_lineage` 图的一等节点：
派生边 `DERIVED_FROM`（卡 → 来源切片）与取代边 `SUPERSEDED_BY`（旧卡 → 新卡）
语义与 PMD EdgeType 对齐，但不复制进 pmd 存储（原文表是唯一事实来源）。四个面
的口径：`parents` = 派生来源链（沿 `DERIVED_FROM` 上溯）、`children` = 派生卡链
（下行）、`siblings` = 与直接派生来源共派生的其它节点、`versions` = 取代链上的
其它版本（旧 → 新）。`hops` 限 1..8（默认 2），视图节点数上限 200；`as_of`
按序过滤，时间旅行不回溯（含中心节点本身，不可见时抛 `LineageNotFoundError`）。
空节点 ID 或未知节点抛 `LineageNotFoundError`，超界 `hops` 抛
`CodingMemoryValidationError`。只做确定性遍历，不做语义推断。

### 条件化冲突分支（同条件互斥才冲突）

`episode_versions` 新增 `cond` 列（旧库打开时自动迁移）：经验卡的失效与取代只在
**同条件**之间发生——失败判定只失效同条件的有效版本，新卡只从同条件的已关闭前驱
接 `SUPERSEDED_BY` 边；不同条件的卡并存为分支，互不取代。条件只来自验证消息的
显式观测行（`metric=... actual=... expected=... <cond>=...` 或口述条件句如
「跨租户价格错误」），由 `dmsa.memory.coding.conditional_branch.event_conditions`
确定性抽取（复用 kernel 观测抽取器，不做语义推断）；同键异值视为条件歧义，回退
无条件语义。`active_branches(db, user_id, patch_key)` 按条件键列出同一补丁下
各分支的有效卡（条件键 → 卡 ID）。无条件判定（`cond=''`）维持既有互斥语义，
历史行为不回归。

2026-12-13 更正：`actual` 与 `expected` 成对出现且相等的观测行是**通过观测**，
`dmsa.memory.coding.extraction.line_verdict` 不再把它当作断言展开判为失败（不等才是失败；
行内另有失败信号或非零退出码时仍按失败计；只带 `actual=` 的断言展开行维持失败）。此前
「修复 + 验证通过 + 带条件的通过观测」在同一消息里会产生一个虚假的失败事件，当场关闭刚建
的经验卡——条件分支对机器可读观测等于不生效。验收用例覆盖三组正反对照
（`tests/test_conditional_branch.py`）：同版本不同环境（不同条件并存 / 同条件取代）、
同名接口不同语义（`module` 条件并存 / 同模块内失败只关该分支）、撤销后重试（重试通过只
重开该条件并从已撤销前驱接取代边 / 另一条件被撤销不影响它）。两点已知口径：`cond=''`
同时表示「未声明条件」与「确实无条件」，二者尚无显式区分；补丁键按补丁**出现的那一次**
（所在消息 + 消息内偏移）计算，同一补丁文本在后续请求里重新出现会得到新的键，重开的
分支靠 `(topic, path, cond)` 接取代边而不是靠补丁键。

### 隐式条件抽取（离线可选，模型辅助）

`dmsa.memory.coding.implicit_conditions` 提供隐式条件的语义抽取：`ImplicitConditionExtractor(complete)` 接受注入的文本补全函数（单个
提示词进、模型原文出），从验证消息自由文本抽环境/场景限定词（platform、runtime
版本、locale、tenant、region 等），输出与显式抽取同形的条件元组。模型输出严格
校验（容错阶梯：剥围栏 → 剥 `<think>` 块 → 从首个 `{` 取第一个完整 JSON 对象，
只定位不改写；之后必须是 `{"conditions": {...}}`、键 `[a-z][a-z0-9_.-]{0,31}`、
值不含空白/逗号/分号/等号、至多 4 对，逐项核对），不合即抛
`CodingMemoryValidationError`，不静默修正；同一模型回答内同键异值视为歧义，回退
无条件。`event_conditions_with(text, extractor)` 融合显式与隐式条件：显式键优先，
模型只补显式没有的键，确定性键不会被模型改写。`rekey_conditions(db, user_id,
extractor, patch_key=None)` 离线重算 `episode_versions.cond` 并返回改动行数：条件
取自各卡验证证据所在消息（按消息 ID 顺序先者优先），整体原子提交（任一条抽取失败
全部回滚），只改条件键分组、不重放历史失效/取代判定。写入路径保持零依赖确定性，
模型客户端由离线管线提供；抽取质量见
`benchmarks/results/implicit-conditions-probe-1212*.json`（合成夹具探针，本地代理
指标，非语料级准确率）。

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
`task_gate_rejected` 事件。没有任何任务样本时门禁不通过（`checked=0`）。

`TaskGateReport` 自 2026-12-13 起分开显示成功样本（方案 §5.4）：
`successful_tasks_checked` / `failed_tasks_checked` 是按任务终态拆分的已核对样本数，
`protected_success_tasks` 是已确认证据仍被候选策略召回的成功任务数，`protection` 三取值
互斥——`success_tasks_protected`（核对过成功任务且证据都还在）、`no_successful_tasks`
（只核对过失败任务或没有样本，没有任何成功任务受保护）、`success_evidence_lost`。
`passed` 只说明没有成功任务丢失已确认证据：只核对过失败任务时它同样成立（从失败中学习
的激活回路不受影响），但此时 `protection='no_successful_tasks'`，读事件不能把 `checked > 0`
当作成功任务已受保护。新增字段带默认值，按位置构造的旧调用不受影响；`to_dict()` 一并落盘。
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
(`offline-rsi-gate-v3`) additionally requires no per-case recall regression, no per-case NDCG
regression, no token growth on cases without a gain, and at least one strict improvement
in recall, ordering quality or measured transparency. `run_replay` accepts an optional
`transparency_scorer` (`dmsa.gradient.TransparencyScorer`) that scores each case's hits
as `(supersession_delivery, provenance_accuracy)` in `[0, 1]` (`None` = unmeasured);
measured dimensions must be all-or-none across the report, may not regress per case,
count toward the strict-improvement requirement, and a measured gain exempts the cost
rule. `CaseResult` carries the two optional fields; `ReplayReport` exposes
`mean_supersession_before/after` and `mean_provenance_before/after` (`None` when
unmeasured). Since 2026-12-12 `CaseResult` also exposes `ndcg_truncated`
(ideal DCG truncated to `min(K, |relevant|)`, matching standard truncated NDCG)
alongside the legacy `ndcg` (untruncated ideal, kept for historical traceability);
`ReplayReport` exposes `mean_ndcg_truncated_before/after`, and `to_dict()` records
the scoring-caliber versions in `metric_versions`. Gate verdicts still use the
legacy caliber — the gate comparison is unchanged. Unmeasured reports keep the exact
`offline-rsi-gate-v2` verdicts; the
version label changed because the ruleset grew, so old reports must be re-executed.
`PolicyRegistry.register` accepts only reports
executed in the current process through `run_replay`; it atomically persists
candidates and decisions. `rollback(version)` selects a previously accepted
policy. This API is for development evidence; runtime feedback does not train
or activate policies automatically.
## HTTP integration notes

See the [generated HTTP reference](reference.md) for the route list. Feedback,
task results and policy routes require an RSI instance. `POST /search` accepts an optional
`task_id` that is bound to the retrieval trace; `POST /task_result` stores the verified task
outcome separately from retrieval feedback. `/add` and `/search` also accept an optional
`repo` string that selects the repository partition (`user#repo`); `/add` echoes it back so
callers can confirm which partition was written. It does not close the
injected `CodingMemory`; the CLI owns and closes its own database connection.
Authentication accepts `Authorization: Bearer <key>`, `Authorization: Token
<key>`, or `X-Api-Key`. Both `/add` and `/search` accept strings or ordered text and inline image parts.
Search uses `user_id` and `repo`. `options` accepts a list of strings. The `/v1/runs` protocol is not implemented.

Install `hermetic-dmsa[http]` and run `dmsa-memory-http --profile sparse-dev`
for the explicit local sparse-only profile. `--profile competition` supports
`text-embedding-v4` over the existing OpenAI-compatible adapter, or
`qwen3.7-text-embedding` and `qwen3.7-text-embedding-flash` over the DashScope native API adapter. Qwen uses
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

文本选择题可传 `options: ["Paris","Rome"]`，目前处理函数不读取该列表。对于支持的事实句式，`valid_at` 接 ISO 日期，`known_at_revision` 指定当时已知的最大写入版本。例：先写入 “Alice reports to Bob.” 和 “Bob lives in Paris from 2023-01-01.”，再用 `{"user_id":"u","query":"Where does Alice's manager live?","valid_at":"2024-01-01","known_at_revision":2}` 取两条原文。图片按同一仓库和版本隔离。

代码检索由 RSI 执行时回传 `policy_version` 和 `trace_id`。比赛 profile 默认使用冻结策略；设置 `DMSA_FROZEN_POLICY` 指向本地已通过验收的 JSON，重启后所有用户使用相同版本。冻结状态下 evolve 返回 `frozen`。离线验收、数据格式与回退见[算法说明](../algorithms/diagnostic-evidence.md)。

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

用比赛原命令追加 `--candidate-chain` 即可通过普通 `POST /add`、`POST /search` 验收候选。请求 JSON 不变。新选项与 `DMSA_FROZEN_POLICY` 互斥；正式部署继续由通过门禁的冻结策略决定。通过 Python 配置 `SearchPolicy(history_chain=1)` 可看单入口对照，`2` 返回整条链，`0` 沿用原有装包（默认 `0`，需手动开启）。服务从该用户和仓库的已写入历史取出处，支持按写入版本查询。

第一条可交付证据的内容可带有如下前缀。每个 `@` 后是原始切片 ID。缺少来源的项写为 `missing`，很小的返回预算优先保住原文。检查结果描述历史补丁当时的验证。

~~~text
[history-chain]
entry=p/api.py::wrapper @<原文 ID>
implementation=p/impl.py::total @<原文 ID>
patch_check=tests/p/test_impl.py::test_total PASSED @<原文 ID>
~~~

`history_chain=2`（默认 `0`，需手动开启）时还会附一条 `[root-cause]` 因果链笔记（`1` 不附），把缺陷修复的
入口前移到失败现场、后延到引入版本。链条各段只认原文证据，缺证据显式 `missing`；
没有失败节点（pytest 判定行）就不产出该笔记：

~~~text
[root-cause]
failure=tests/p/test_api.py::test_open FAILED @<原文 ID>
frames=p/impl.py::load @<原文 ID>
change=p/impl.py::total @<原文 ID>
introduced=v1.2.3 @<原文 ID>
~~~

`failure` 是 pytest 判定为 FAILED 的唯一测试节点；`frames` 是同一段失败输出回溯里的
最深帧（失败现场）；`change` 只从上面 `[history-chain]` 的 `entry` 复制，不自造；
`introduced` 只认显式表述（`first bad commit` / `regressed since` / `引入版本` 等）
中的版本号或提交哈希。链条不跨段猜链接，也不生成修复方案。

本地解题器可用 `SourceReader.read(..., target=("p/impl.py", "total"), token_count=count)` 将补读限定到当前文件的指定定义。如果符号已消失、有歧义、目标行全已展示或预算不足，返回 `None`。

`SourceReader.target_status((path, symbol), shown)` 在当前快照中返回 `missing`（无定义或同名有歧义）、`already_shown`（目标行都已展示）或 `unseen`。本地补读器最多返回两个有出处的未读窗口，优先后端与已通过的历史测试，然后是入口。测试正文只从父版本读取，只读。三个位置均无出处时，可按原题做一次补读。

启用 `observation_weight`（默认 `0`，需手动开启）后，撤回可引用返回的完整 64 位来源编号，或同时给出 `metric`、全部条件和 `expected`，可再给 `actual`。检索按同一会话和可见版本解析；模糊撤回保留历史，明确说“撤回上一条”才按最近观测处理。否认曾撤回会保留原证据。

### 用历史源码给跨文件调用标出处

采集端持有同一 Git 提交的原文时，可向普通 Add 写入静态调用观测。下面的 `commit_sha` 是完整提交号，`files` 是仓内相对 Python 路径到该提交正文的映射。只把确实读取过的文件放进去。Search 不访问 Git 或用户工作目录。

~~~python
from dmsa.memory import SourceMessage, snapshot_witnesses

receipts = snapshot_witnesses(commit_sha, files)
if receipts:
    memory.add(request_id, user_id, session_id,
               [SourceMessage("tool", receipt) for receipt in receipts], repo=repo)
~~~

HTTP 客户端可将同一批字符串放入 `POST /add` 的 tool 消息。使用已有的 `--candidate-chain` 或 `history_chain=2` 搜索时（`history_chain` 默认 `0`，需手动开启），题面点名入口且命中该观测，`static_source` 给出历史提交号、调用行和目标定义行，两端的 `@id` 指向同一条原文。它表达该版本的静态调用关系。服务校验记录的格式与导入关系，Git 内容的来源由采集端负责。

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

多条观测按字符串排序、去重，用逗号连接。深拷贝写作 `deep:copy.deepcopy`。在 `history_chain=2` 下（默认 `0`，需手动开启），命中有观测的候选时，明确的复制查询会优先要求操作和对象匹配。成功时，`historical_operation` 和 `historical_test` 引用同一条工具记录。候选中有复制观测却没有相符对象时会返回 `missing`。没有观测字段的旧历史继续按用例名检索。采集在调用方进行，比赛服务只读取已经写入的证据。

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

同一用户与仓库使用 `POST /search`，策略 `history_chain=2` 时（默认 `0`，需手动开启），返回可容纳的行为摘要及原记录引用。原文可选 `helpers=<旧路径>::<函数> <当前路径>::<函数>`、`example=<输入关系> <实测示例值>` 和 `<输入关系> helper.return value address`。每个被提升的外部变化指标至少需要一个稳定对照。普通症状查询可通过发送者、等值关系、适用类型及通知症状匹配。返回头含 `behavior=`、`test=`、变化值与对照值。相同版本和操作下的第二份佐证可出现为 `corroborating_test=`。同一输入、同一指标的互斥实测显示为 `behavior_conflict=`，并附两份引用。格式不完整、仅命中半份消息或写入晚于查询截止点时，跳过相应回执。

### 从原有测试文件和 pytest 输出查证

按现有 `/add` 消息格式传入 `role="tool"`。工具展示的 Python 测试源码使用已有的 `python path=tests/test_x.py` 代码围栏。符合“复制、修改一侧、检查另一侧”或“同一对变量分别相等且不是同一对象”的直线断言会进入索引。普通 pytest 长格式失败日志需要同时包含单一失败节点、对应文件及行号、源码断言、pytest 展开的断言和失败汇总。仅有通过状态或仅有一段代码时，不会生成实测失败。

`history_chain=2`（默认 `0`，需手动开启）下的 Search 可以返回 `historical_expectation=<测试节点> source_message=<来源消息>`，以及带字符偏移的原文；实际失败则使用 `historical_failure=`。同一测试里的断言预期和实测失败独立检索。HTTP 服务无需运行历史代码。RSI 发布报告新增 `noisy_bug_lower`、`noisy_bug_regression_limit`；相应配对样本不足时，`missing_support` 标明缺失的分项。2026-12-12 起发布报告再增 `bug_relevant_lower`、`bug_relevant_regression_limit`（四个子组对称退步保护，bug/relevant 的定向退步不再被整体净增遮住）；配对完整性检查要求同一 `(split, repo, task, seed)` 的各噪声臂共享同一代码版本、测试哈希、任务类型与模型（`history_hash` 允许随噪声变化），不一致时返回 `status=insufficient_support`、`missing_support=["pairing_integrity"]` 并在 `pairing_mismatch` 列出冲突组。`trials` 携带可选 `frozen_holdout` 冻结清单（`"repo/task"` 字符串、`{"repo","task"}` 字典或二元组）时逐项核对整题缺失，缺席任务返回 `missing_support=["frozen_task_missing"]` 并在 `frozen_task_missing` 列出；未提供清单时行为不变（发布/拒绝报告含 `frozen_manifest_expected`）。

验证证据的字段级绑定口径（2026-12-12）：同一行出现多个具名测试时，每个测试按文件名对应唯一解析到一个待测补丁、且整行判定为全通过时逐对产出验证区间（含完整 `::node` 后缀）；任一无法唯一解析或整行含失败信号时留待确认，不为覆盖率把测试挂到无关补丁。同一补丁的第二条具名验证并入开卡的验证证据区间（多对多），附加验证须与补丁正文词元相关；无关套件的匿名汇总与同包外无关具名测试（包范围回退弱绑定）不构成强验证。

查询非对称相等或明确交换比较操作数时，`history_chain=2`（默认 `0`，需手动开启）可以在普通 `/search` 响应里返回两类来源。测试里有相反方向的两条明确断言时，使用 `historical_expectation=`。当依据来自测试的文档字符串，使用 `historical_test_doc=<pytest 节点> source_message=<消息 ID>`，后接带 `chars=` 偏移的完整原段落。这个标签说明测试作者写了什么。是否运行过该测试由独立回放记录。两个接口都沿用已有请求格式，升级后旧工具消息自动补建索引。

### 由旧测试定位跨文件实现

启用 `history_chain=2`（默认 `0`，需手动开启）时，普通 `/search` 可在已选中的测试证据下附带 `historical_dispatch=`、两行 `observed_target=` 以及可选的 `observed_helper=`。调用方须已通过 `/add` 写入同一历史提交的工具回执。服务只检索已写入的数据。

- `dmsa.memory.dispatch_receipts(revision, source_message, node, files, calls, hits)` 供能运行旧测试的工具调用。`calls` 按完整 pytest 参数节点记录四元组（调用文件、调用行、目的文件、限定方法名），`hits` 按同一组节点记录各文件的实测行。调用方先确认所有参数完整通过，再将返回的字符串逐条以 `role="tool"` 发送到 Add。原测试消息及回执须属于同一用户、仓库和以提交哈希命名的会话。
- `read_dispatch(..., token_count=..., prefer_helper=False)` 用完整的 Search 返回头、调用方的提交哈希、源码和已展示行核对位置。确认另一文件尚未展示时，返回一个 `SourceRead`；选择 `prefer_helper=True` 则查找实测辅助方法。条件不足返回 `None`。
- `read_dispatch_branches(evidence, revision, files, shown, token_count=..., max_tokens=256)` 返回最多两个 `SourceRead`，共享总预算。选择依据是互斥分支中同一方法接收了不同参数。条件不足返回空元组。

### 用历史检查守住候选补丁

`invariant_baseline(source, node, revision, recipe, runs)` 接收旧测试消息 ID、pytest 节点、提交哈希、检查配方的 SHA-256，以及至少两次独立运行的 `{检查名: bool}`。调用方负责完整运行配方。两次结果一致且至少有一项通过时，返回 `InvariantBaseline`。把 `record.encode()` 作为同提交会话的一条 tool 消息送给 `/add`。检查名只接受字母、数字、下划线、连字符和点，长度上限 160。

`history_chain=2`（默认 `0`，需手动开启）的普通 `/search` 可在原测试后交付 `historical_invariants=`。父版有失败时，`parent_failed_check=` 给出一个可重放的场景。找到操作和检查相同的通过样本时，`parent_passed_control=` 给出对照。完整头部还包含配方、基线、提交和回执 ID。运行器按这些字段核对本地已注册的检查程序，保留逐项父版记录供重放。

`invariant_delta(record, recipe, parent, runs)` 返回两个按名称排序的元组，依次列出原先通过而现在失败的项、原先失败而现在通过的项。调换配方、缺项或复测不一致会抛出 `DMSAError`。保护已有行为时拒绝有退步的补丁。若还要证明修复有进展，可额外要求第二个元组非空。

### 从回执取回可读的失败样例

`invariant_examples(record, observations)` 接受至少两次独立运行。每次都是完整的 `{检查名: (输入文本, 期望文本, 实测文本)}`，调用方使用一致的值编码。函数核对逐项真值与原基线指纹，只把指定的失败样例和通过对照编码成一条短消息。把原基线及这条消息分别以 tool 角色送入同一提交会话的 `/add`。历史输入输出可由工具执行可信配方后提供。

启用 `history_chain=2`（默认 `0`，需手动开启）后，普通 `/search` 可在原测试引文旁返回 `parent_failure_example=`、可选的 `parent_control_example=` 与明细出处。当两份可见明细互相矛盾时，搜索仅交付能独立核实的基线。旧库首次打开时补建同名序列断言的索引。

`invariant_witness(record, recipe, parent, runs)` 返回状态、失败检查名和对照检查名。有原通过项丢失时返回 `regressed`；父版指定的失败项继续失败时返回 `unresolved`；守住原通过项且修复了指定项时返回 `verified`。缺项、基线指纹不符或重复运行结果不一致会抛出 `DMSAError`。独立目标测试另行判分。

启用 `history_chain=2`（默认 `0`，需手动开启）时，序列类测试的历史引文可附带 `historical_preserve=chars=… assert …`。它引用前文同一个 `source_message`，只在 Search 同时获得对应父版失败明细时交付。引用来自原测试文本，调用方仍按本地测试结果判断候选补丁。

### 实验性记忆适用性

`SearchPolicy(applicability=1)` 在证据装包时启用适用性检查。默认值 `0`、需手动开启，
沿用现有策略。实验策略以写入请求为单位核对已召回的来源切片。结构化观测可用
`metric=writer mode=rollback expected=clean actual=dirty` 表达组件、条件和失败现象。
同条件、同期望值且先失败后通过的工具记录可支持这条历史经验，后续可比结果
如果再次失败，先前的通过记录即失效。缓存隔离场景也支持自然语言触发条件，
并要求工具报告对应隔离检查的最后可见结果为通过。条件不足或冲突时，
输出带历史来源的诊断提示。无法识别结构化条件或已支持场景的记忆仍按原策略装包。

# Console API (dmsa-console)

`dmsa-console` 是 L4 旁路运维层（`dmsa.console`），默认只读、只监听 `127.0.0.1`
（默认端口 8765，是项目唯一的前端控制台）。
需要 `pip install "hermetic-dmsa[console]"`（等价于 `[http]`）。
FastAPI 不可用的精简环境可用零依赖只读备胎 `dmsa-memory-browser`
（默认端口 8766，为控制台让位；无写操作、无评测板块）。

```powershell
.venv/Scripts/python.exe -m dmsa.console.cli --database ~/.dmsa/coding-memory.sqlite --repo-root .
```

外部数据集目录在仓库外时，用 `--dataset-root`（可重复）显式放行，例如
`--dataset-root /path/to/datasets`；
该目录不存在时启动直接报错，不会静默忽略。

能力开关（缺一即 403）：`--allow-writes` / `--allow-jobs` / `--allow-models`。
令牌优先从 `--token-env`（默认 `DMSA_CONSOLE_TOKEN`）读取，接受 `Authorization: Bearer`、
`Token` 或 `X-Api-Key`。环境变量为空、未指定 `--no-auth` 且未启用个人回环免登录时，启动会生成一个随机令牌并
持久化到数据库同目录的 `console-token`。启动日志只提示文件位置。首次使用时在控制台的「设置访问令牌」中填入文件内容。已存在的令牌文件会被复用，所以浏览器里保存的令牌在控制台重启后继续
有效。`--no-auth` 保留"无令牌"旧行为。写请求会校验 `Origin`，跨站请求返回 403。

本机用户可创建空文件 `~/.dmsa/console-loopback-no-auth`。当监听地址为 `127.0.0.1` 或 `::1` 且未提供环境令牌时，控制台跳过令牌认证，与端口无关。此时本机其他进程也能使用已开启的能力。删除该文件并重启可恢复默认认证。

所有接口的 `scope` 参数都接受 `/api/facets` 给出的 `user#repo` 分区键，后端用
`dmsa.console.services.scope_utils.split_scope_key` 拆成 `user_id` 与 `repo` 再交给记忆层
（显式 `repo` 参数优先于键内仓库子域；键以 `#` 开头返回 400）。检索类响应里的 `scope`
回显拆出的 `user_id`，治理与 RSI 写接口回显调用方原值。

所有 `/api/` 下的 `POST` / `PUT` / `PATCH` / `DELETE`（含 403 与失败请求）都会写入只追加的
审计库 `benchmarks/results/.console-jobs/audit.sqlite`，可用 `GET /api/audit` 查询。

## 概览与记忆（只读）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 存活探针 + 能力开关（无认证） |
| GET | `/api/capabilities` | `writes` / `jobs` / `models` / `token_required` |
| GET | `/api/overview` | 计数、可选表行数、冲突状态、语料身份、向量覆盖 |
| GET | `/api/timeline?bucket=day\|week\|month&scope=` | 按时间聚合切片/请求/会话 |
| GET | `/api/facets?limit=` | scope/角色/结果（含计数）、符号、路径候选 |
| GET | `/api/memories` | 分页筛选（`scope` `request` `session` `role` `outcome` `kind` `facet` `path` `symbol` `vector` `embedding` `dimension` `revision` `message_index` `q` `from` `to` `char_from` `char_to` `sort` `page` `all=1`） |
| GET | `/api/memories/{chunk_id}` | provenance、经验卡、证据字段、血缘、使用统计、同消息邻居 |

## 检索（只读，执行真实检索）

`POST /api/search/sparse`、`/api/search/explain`、`/api/search/hybrid`、
`/api/search/as-of`、`/api/search/rsi`。`/api/search/rsi` 走 `IntegratedRSI.search`
并返回 `trace_id`，供标注工作台使用。

## 治理与运维

只读：`GET /api/governance/trust?scope=`、`/api/governance/effectiveness?scope=`、
`/api/conflicts?scope=`、`/api/procedures?scope=`、`/api/consolidations?scope=`、
`/api/transfers?scope=`、`/api/graph?scope=&root=&depth=&limit=`（节点 ≤300、边 ≤900）。

写（`--allow-writes`）：`POST /api/governance/forget`、`/api/governance/restore`、
`/api/conflicts/resolve`、`/api/procedures`、`/api/consolidate`、`/api/transfer`、
`/api/memories`（`add_guarded`）、`/api/memories/import`（单次 ≤500 条，返回
`imported`/`skipped`/`errors`）、`/api/scope/delete`（`confirm` 必须等于 scope 名）、
`/api/reindex`、`/api/snapshot`。

## 评测

### 横向记忆评测：同题比较多个系统

横评接口使用控制台同源认证和能力开关。注册、切片和项目修改需要
`--allow-writes`，Dry-Run、实验启动和失败重试需要 `--allow-jobs`。元数据与逐题检查点
保存到 `benchmarks/results/.console-jobs/comparison.sqlite`，结构化事件同时写到
`logs/<experiment_id>/<run_id>.jsonl`。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST/GET | `/api/datasets` | 注册 JSON/JSONL 的 `source_path` 与 `field_mapping`，返回 `registered` 数据集 |
| POST | `/api/datasets/check` | 只读预检。文件副本检查全部题，路径引用读取前 3 题。返回 `items` 样本预览 |
| POST | `/api/datasets/import` | 需写权限。重新校验文件，原子保存标准化题目及「导入全量」切片 |
| GET | `/api/datasets/{id}/preview` | 快速预览，最多读取前 10 条 |
| GET | `/api/datasets/{id}/samples` | 按原顺序浏览全量样本。先用 `q` 在 ID、类别、问题、参考答案和历史对话中做不区分大小写的子串搜索，再按 `offset`（默认 0）和 `limit`（1 至 500，默认 500）取页。返回总数 `total`、命中数 `matched` 和摘要 `items` |
| GET | `/api/datasets/{id}/samples/{position}` | 按摘要中的 `position` 读取含完整对话的标准化样本。位置从 0 开始，搜索后仍表示在原数据集中的位置 |
| POST | `/api/datasets/{id}/splits` | 用固定 `seed` 按条数抽样，`count: null` 冻结全量切片 |
| GET/POST/PATCH/DELETE | `/api/systems`、`/api/systems/{id}` | 管理 `http_custom` 和 `local_python`，凭据只接受 `env:NAME` |
| GET | `/api/systems/health` | 读取持久化状态，`top_k` 可传项目 ID 到整数的 JSON 映射 |
| POST | `/api/systems/checks` | `ids` 为项目列表，`kind` 选 `light` 或 `full`，返回 202。可传 `top_k` 映射，轻检 `interval` 可选 0、30、60、300 秒，0 表示手动刷新 |
| POST | `/api/systems/{id}/dry-run` | 独立命名空间执行 `ingest → search → reset` 并返回耗时 |
| POST/GET | `/api/experiments` | 冻结系统快照并异步执行同一切片的横向实验 |
| GET | `/api/experiments/{id}/stream` | SSE 进度与结构化日志，支持 `Last-Event-ID` 补发 |
| POST | `/api/experiments/{id}/retry-failed` | 只重跑失败样本，成功检查点保持不变 |
| GET | `/api/experiments/{id}/compare`、`/cases` | 汇总 F1、Judge、P50/P95、Token，或按题号查看分歧 |

文件副本用 JSON 请求传入 `filename` 和 UTF-8 文本 `content`，保存时再提供显示名 `name`。单文件最大 32 MiB，含转义的请求和展开后的题目各限 64 MiB 加 64 KiB。默认 `format=mapped`，支持与路径注册相同的 `field_mapping`。每题需要唯一 `case_id`、对话数组 `sessions`、问题 `query`、参考答案 `ground_truth` 和类别 `category`。校验失败不会发布部分题目。导入后 `storage=import`，详情与新切片使用已保存的数据，原文件可以移动。路径引用使用 `storage=reference`，每次取样都需要原文件。

一条记录包含多个问题时，接口支持 `format=nested`。例如 `{"id":"r1","messages":["我喜欢科幻。"],"questions":[{"question":"喜欢什么类型？","answer":"科幻"}]}`。可用 `part` 指定分组值，默认 `all`。系统把共享对话和每道问题组合成独立题目。结果含总记录数 `records`、分组外记录数 `other_split`、无题记录数 `no_probe`、无答案跳过题数 `no_answer`、关键词题数 `keyword_cases` 及可导入题数 `total_cases`。关键词仅作近似问答参考，无法判断工具执行或其他行为。

网页导入的文件名与业务场景无关。网页按数据结构建议字段路径，用户可修改。浏览器核对可选的辅助文件、展开多题和筛选分组后，向接口提交标准化的题目。网页显示的跳过数按原文件计算，服务端重新校验收到的题目。路径引用只适用于一条一题的文件。控制台切片固定题目内容，不代表原始数据集已完成人工复核。

实验和试跑响应都带 `official_score: null` 和本地代理指标徽章。未配置模型时，答案取首条
记忆并计算确定性 token-F1。模型相关配置需显式开启 `--allow-models`，评测快照和日志会
脱敏。旧 `/api/eval/*` 模板接口继续保留，两个存储互不迁移。

1. 在源码工作区安装 `.[console]`。传入 `name` 和仓库或 `--dataset-root` 允许目录中的 `source_path`。JSONL 每行一题，JSON 用对象数组或单题对象。默认读取同名字段。下面的映射适用于嵌套会话。注册后调用预览检查字段，再用 `{"name":"smoke","count":10,"seed":42}` 创建切片。题号在同一切片内唯一。GET 列表保留旧清单的 `items`，新注册的数据集见 `registered`。

    ```json
    {"case_id":"$.question_id","sessions":"$.haystack_sessions","query":"$.question","ground_truth":"$.answer","category":"$.question_type"}
    ```

2. 注册本地臂时用 `{"name":"DMSA","version":"local","adapter_type":"local_python","connection":{"arm":"dmsa"}}`，另有 `sparse` 和 `no_memory`。本机 Docker 服务可选 `mem0` 或 `memobase`，使用差旅评测适配器的固定回环地址。两者的试跑和正式运行均需开启任务与模型权限。Memobase 优先读取 `MEMOBASE_API_KEY`。未设置时，仅默认本机端点可从 `~/.dmsa/memobase-env-path` 所指的部署文件中读取 `MEMOBASE_ACCESS_TOKEN`。路径文件只填部署文件的绝对路径，不填令牌。切换配置后重新试跑即可，启用认证的 Mem0 读取 `MEM0_API_KEY`。每题按独立用户写入合并后的历史、检索并清理。自定义 HTTP 的三个操作都必须携带命名空间。端点可以是路径或包含 `path`、`method` 的对象。整值模板保留数据类型。认证头使用环境变量引用，编辑同一地址时回传掩码可保留原值。先用合成题试跑，确认服务端按命名空间清理。

    ```json
    {
      "name":"Example", "version":"v1", "adapter_type":"http_custom",
      "connection":{
        "base_url":"https://memory.example.org",
        "headers":{"Authorization":"Bearer env:MEMORY_API_KEY"},
        "endpoints":{"ingest":"/add","search":"/find","reset":{"path":"/clear","method":"DELETE"}}
      },
      "payload_mapping":{
        "ingest_body":{"user":"{{namespace}}","messages":"{{turns}}"},
        "search_body":{"user":"{{namespace}}","query":"{{query}}","limit":"{{params.top_k}}"},
        "reset_body":{"user":"{{namespace}}"},
        "search_response_path":"$.results[*].memory"
      },
      "default_params":{"top_k":5,"ingest_wait_ms":500,"concurrency":2,"timeout_sec":30}
    }
    ```

3. 创建实验时使用返回的 ID。示例中的 `overrides` 只影响本次运行。单机使用一个控制台调度进程，实验依次出队，实验内每个系统按各自并发上限运行。每题独立执行，参考答案只供评分。切片创建后，文件变化不影响原题。项目修改或删除也不会改写历史实验。环境变量在工作进程启动时解析，轮换密钥后重启控制台。

    ```json
    {"name":"同题比较","dataset_id":"ds_example","split_name":"smoke",
     "system_ids":["sys_a","sys_b"],"overrides":{"sys_a":{"top_k":3}},
     "evaluator_config":{"judge":"exact_match"}}
    ```

4. `GET /api/experiments/{id}` 返回各运行的 `progress`。其中 `completed` 只计成功，另列 `failed`。队列和运行中的实验在进程中断后会保留成功检查点，重新启用任务时将未完成题标为失败。SSE 默认消息含 `type`、`run_id`、`status`、`progress` 和 `message`，终态断流。需要认证时用带认证头的流式 fetch。
5. `compare?group_by=category` 按类别汇总成功题，P50/P95 取检索毫秒数的最近秩。开放题的 Judge 默认空，可选 `exact_match` 或指定 `judge_model`。指定 `answer_model` 会统一生成答案。两个模型使用部署方的 `OPENAI_BASE_URL` 和 `OPENAI_API_KEY`。Token 包含回答、裁判以及实验配置中的本机抽取和精排用量，不含外部记忆系统内部开销。无模型调用为 0，用量缺失为 null。`cases?diff_only=true&limit=50&offset=0` 只展示至少两组成功结果在 F1 或 Judge 上不同的题。两种查询均支持 `category` 筛选。

### 本地 DMSA 横评配置

进入「评测 → 记忆项目」，点顶部「DMSA 功能开关」打开通用项目，或点任一 DMSA 项目右侧的「功能开关」。旧项目如显示「沿用旧项目配置」，在「DMSA 实验预设」选择具体预设才会展开各项。选「接入新项目」时使用本地适配器和 `dmsa`。原始基线、核心创新、全部创新、向量增强、混合检索、完整候选都可以单独命名保存，也可以复制后改一项。

**横评默认值**来自 `dmsa.toml`。文件中的 `[comparison.features]` 逐项覆盖 `[features]`，`[comparison].lexical` 覆盖 `cjk_bigrams`。随项目提供的文件为横评开启条件化局部更新、失效传播和中文双字加三字检索。向量、混合检索和精排默认关闭。横评使用单独的模型权限。运行环境的 `DMSA_FEATURE_*` 只影响沿用默认策略的实例。

每个项目的 `health` 分开保存轻检和完整测试摘要。列表和向导在可见时默认每 60 秒轻检，可关闭。完整测试需要手动发起，换页后继续，重启中断时需要重试。零召回仍可评测。向导提交 `check_ids` 映射，后台核对每个项目实际配置与最近通过的 `last.id`。旧客户端可省略该字段。

「记忆项目 → DMSA 功能开关 → DMSA 实验预设」中的「DMSA 检索优化实验」采用 `cjk23-joint`、本机 ONNX 与加权 RRF，保留原文并关闭精排。仅支持返回 `retrieval_trials: true` 的新版横评服务。已有进程如未加载新版，需要先正常重启。新增实验仍需原有模型权限。本机 `dmsa-eval-qwen3:` 回答别名只允许使用配置的 Ollama 回环地址，不向它传递公共服务密钥。

服务返回 `direct_evidence: true` 时可选「DMSA 原句直答实验」（`reranker = "qwen3-8b-direct"`）。该横评模式只接受原始对话，关闭 RSI 和多证据组合。首轮展开同义检索键，向量仍编码原问题。核验只调用一次本机 8B，缺少候选或明确编号完全未命中时跳过。有效引文完整覆盖一条不超过 96 字符的简单记录且回答模型为本机同一 8B 时，直接返回原件文本。多原件或复杂问题继续调用配置的回答模型。原句保留原始人称。审计字段 `verification.reused` 只在实际复用时为真，`calls` 和 `answer_calls` 分别计核验及另行答题次数。此模式不会改变普通 HTTP 和 MCP 检索。

两个核验预设在需要生成答案时，按交付顺序同时发送原件和已核验引文。审计字段 `verification.spans` 按原件记录引文起点（从零计）和字符数。横评值判定规则 2.2 排除数字内部的部分命中，并接受常见带单位整数的等价写法，例如“二十五分钟”和“25分钟”。不折算无单位编号，不覆盖所有中文数字或单位换算。旧批次保留原评分。

新版服务返回 `answer_verification: true` 时可选择「DMSA 证据核验实验」。它使用 `reranker = "qwen3-8b-check"`，仅用于横评原文组，关闭 RSI 和多证据组合。核验与精排二选一。需要本机模型权限，保留原有回答器和评分规则。审计字段 `verification` 记录候选编号、判定、补查情况与调用成本。模型输出无效时该题执行失败，不计作正确拒答。

`GET /api/systems` 返回 `items`、校验后的 `retrieval_defaults` 和 `parameter_defaults`。后者只含 `top_k`、`concurrency`、`timeout_sec`。新 DMSA 项目提交检索配置且省略 `default_params` 时自动采用这三个值。文件错误时返回 `retrieval_error`，已保存的项目仍可查看。提交 `connection.retrieval: {}` 按文件展开，逐项传入的值优先。省略整个 `retrieval` 则保留旧项目加载方式。保存后，完整配置固定在项目内。改文件后刷新项目列表，选择「通用配置文件 · dmsa.toml」再保存可更新指定项目。网页保存只改项目，历史实验保留原快照。

在源码目录运行 `python scripts/dmsa_switches.py` 可只读核对默认值。加 `--sync` 或在 Windows 双击 `sync-switches.cmd`，可将文件设置同步到本机控制台的「DMSA 通用配置」项目。首次同步会创建该项目，再次同步会覆盖该项目的检索设置、返回条数、并发和超时。控制台需允许写入。

`POST /api/systems` 的最小实验请求为 `{"name":"我的配置","adapter_type":"local_python","connection":{"arm":"dmsa","retrieval":{}}}`。省略整个 `retrieval` 对象才是旧版。示例中的可选字段均已展开。

```json
{
  "version": 2,
  "features": {"scope_revision":1,"support_state":1,"recheck":0,"evidence_sets":0,"source_span":0},
  "lexical":"cjk23", "embedding":"off", "fusion":"off",
  "reranker":"off", "extraction":"raw", "rsi":"off"
}
```

| 字段 | 运行行为 |
|---|---|
| features | 依次表示局部更新、失效传播、主动补查、多证据组合、原文定位。每项接受整数 0、1、2，含义由对应算法决定 |
| lexical | `legacy` 保留原词法，`cjk23` 给双字片段独立的候选通道。`cjk23-protect` 另保护写入和查询中的编号。`cjk23-joint` 再启用词面分组、时间排序。这两个实验不能配合纯向量模式 |
| embedding | `off`、`nomic`、`nomic-prefix`、`qwen3-06b` 或 `qwen3-onnx`。前两种 Nomic 分别使用原文和查询、文档前缀。Qwen3 两种后端分别使用 Ollama 与本机 ONNX |
| fusion | 选中向量且设为 `off` 时只用向量生成候选。设为 `weighted_rrf` 时按排名融合，必须选择向量 |
| reranker | `qwen3-8b` 仅重排交付预算内前 20 条，`off` 保留原顺序。`qwen3-8b-pre` 在分差小且通过可见性检查后，按来源消息最多取 12 组，重读确认后再装包。超时或非法排列回到原顺序。与多证据组合或 RSI 互斥 |
| extraction | A 到 F 为 `none`、`raw`、`rules`、`llm`、`cascade`、`oracle`。A 和 F 要求检索关闭且词法为 legacy。F 还要求指定回答模型及逐题确认的来源 |
| rsi | `shadow` 在独立临时库运行 IntegratedRSI，记录轨迹和版本，结束后清理，不发布策略。默认 `off` |

本机向量、模型抽取与精排都要显式启用模型权限。Ollama 的地址固定为回环地址，模型名称为 `nomic-embed-text:latest`、`qwen3-embedding:0.6b`、`dmsa-eval-qwen3:8b-ctx16k`。在源码工作区安装 `.[console,comparison-onnx]` 后可运行 `python -m benchmarks.prepare_qwen`，下载并核对固定版 ONNX 权重和分词器。运行横评本身不会下载模型。缺失权重、向量数不足、维度错、非有限值及无效重排均会产生失败记录。HTTP 嵌入适配器单独校验 Qwen3.7 Flash 的维度上限 1024。

`context` 和 `rubric` 是标准题目可选的顶层字段。前者可指定 `owner`、`business`、`occasion` 和日期 `as_of`。消息以同名范围字段及 `at`、`until` 限制适用区间，日期用 YYYY-MM-DD。先过滤越界消息，再送给适配器。只有评分端和声明为 F 的上界实验可以使用标注。按原始消息顺序从 1 编号，排除的消息仍占原编号。

```json
{
  "case_id":"sample","category":"更正","query":"我以后怎么选座？","ground_truth":"过道",
  "sessions":[["我选靠窗。"],["以后选过道。"]],
  "rubric":{"case_id":"sample","required":[["过道","走道"]],"forbidden":["靠窗"],
    "evidence":[2],"stale":[1],"abstain":false,"reviewed":false}
}
```

每个必需字段给出一组可接受的别名。所有字段和全部必需证据都要命中。拒答题用空字段列表和 `abstain: true`。同一实验不可混用标注题和无标注题。`reviewed` 表示资料提供方已人工核准，系统无法自行证明标注质量。未核准数据和上界组不进榜单。

标注题和明确的过道、靠窗题优先使用规则。旧题没有证据编号时，`text_proxy` 表示只能核对返回文字。每题的 `dimensions` 分别报告正确来源召回、现行值采用、回答正确、避免误用禁值。采用只根据交付证据和回答中的明确选择推断。无法判断返回 null，汇总提供每项分母。无依据猜中单列，最终判分不通过。全题通过率用所有题作分母，Judge 只统计成功且有判分的题。

在运行详情点击「查看本题执行记录」，或从对比报告打开题号。检查 `audit.requested`、`effective`、`stages`、`origins`、`vectors` 和 `query_vectors`。通道快照给出总数并最多保存前 40 个编号。调用次数与改进幅度要分开看。旧快照缺失的字段保持未知。独立回放可用 `python -m benchmarks.comparison.replay EXPERIMENT_ID --output review.json`，自定义评测库另传 `--database`，输出不会覆盖历史。

### 旧版模板评测：任务与产物

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/eval/runs?kind=&evaluation_type=&q=` | 产物摘要列表（`.plan.json` 不计入） |
| GET | `/api/eval/runs/{run_id}` | 摘要 + arm×noise 矩阵 + 任务类型矩阵 + 退化（不含 rows） |
| GET | `/api/eval/runs/{run_id}/rows?page=&page_size=&arm=&kind=&noise=&question_type=` | 服务端分页（默认 40，最大 200） |
| GET | `/api/eval/compare?ids=a,b,c` | 相对第一个 run 的指标差分 |
| GET | `/api/eval/leaderboard?metric=&evaluation_type=` | 代理指标榜单（见下） |
| GET | `/api/eval/templates` | 白名单模板及参数说明 |
| GET/POST | `/api/eval/jobs` | 任务列表（可加 `?status=`）/ 启动（`--allow-jobs`） |
| POST | `/api/eval/jobs/matrix` | 参数矩阵批量入队（`--allow-jobs`） |
| GET | `/api/eval/jobs/{job_id}`、`/api/eval/jobs/{job_id}/log?offset=&limit=` | 状态与增量日志（含历史任务） |
| POST | `/api/eval/jobs/{job_id}/cancel` | 终止运行中子进程或取消排队任务（进程内任务不可取消） |

榜单响应：`{official_score, badge, evaluation_type, evaluation_types, higher_is_better,
metric, metrics[], rows[], unranked[], ranked, total}`。`metrics[]` 是全部产物 headline 指标的
并集（`key` / `count` / `higher_is_better` / `evaluation_types`）；`metric` 为空时后端选
`count` 最大的指标，未知 `metric` 返回 400。`rows[]` 按指标值排序（`rank` 从 1 开始），字段为
`rank / run_id / file / kind / evaluation_type / evaluation_type_source / value / headline /
row_count / size_bytes / modified_at / run_metadata`（不再包含 `dataset` 与 `git_commit`，请从
`run_metadata` 取）。缺该指标的产物全部列在 `unranked[]`（`reason` 为
`metric_not_available`，附 `available_metrics`），`total == ranked + len(unranked)`，不再静默丢弃。
`evaluation_type` 解析顺序为产物字段 → `run_metadata.evaluation_type` → 由 `kind` 派生 →
`unknown`，并用 `evaluation_type_source` 标明来源。

任务快照字段：`job_id / kind / name / status / argv / params / started_at / queued_at /
finished_at / exit_code / error / result / log_available / batch_id / queue_position`，
`status ∈ {queued, running, succeeded, failed, cancelled}`。任务元数据持久化在
`benchmarks/results/.console-jobs/jobs.sqlite`，控制台重启后历史任务仍可查看与读取日志；
上一进程遗留的 `running` / `queued` 任务会被标记为 `failed` 且 `error="interrupted by restart"`。
`POST /api/eval/jobs` 仍然严格：已有任务在跑时直接报错；批量请用
`POST /api/eval/jobs/matrix`，请求体 `{template, base?, grid?, max_jobs?}`（`max_jobs` 默认 8、
硬上限 32），响应 `{jobs, count, rejected[{params, error}]}`——非法组合与超出 `max_jobs` 的组合
进 `rejected`，绝不抛错；`out` 不在网格里时后端按组合序号生成唯一输出文件名。队列并发固定为 1。

大产物（≥256 KB）在首次读取摘要或 rows 时会惰性建立 sqlite 侧车索引
`<artifact>.console-index.sqlite`（同目录临时文件 + `os.replace` 原子替换，按源文件大小与
`mtime_ns` 失效重建；目录不可写时自动回落到内存解析）。侧车后缀已加入扫描黑名单，不会被当成
运行产物，可随时删除。

所有评测响应强制 `official_score: null` 并带 `badge`（本地代理指标），由
`dmsa.console.serializers.with_official_badge` 注入，前端徽章不可关闭。
任务模板固定为 `coding-proxy`、`vertical-longmemeval`、`coding-selftest`、
`vertical-travel`；参数经枚举/范围/路径白名单校验，`--agent-argv`、`--model`、
`--api-key-env` 永不暴露，需要 embedding 的 arm 一律拒绝。

差旅模板（`vertical-travel`）：跑 `benchmarks.vertical.multi_cli --kind travel`，
臂可选 `no_memory` / `sparse_evidence` / `sparse_evidence_dated` / `recency_evidence`
（DMSA 自研臂）与 `mem0` / `memobase`（外部记忆后端臂，走后端本地 HTTP 接口，
不经过 DMSA 检索层）；同一份数据集的多个臂落在同一张报告里横比。数据集是**目录**
（必须含 `arcs.jsonl`），允许放在仓库根内，也允许放在显式配置的
`--dataset-root` 目录内（可重复传）；其它路径一律拒绝。结果文件写入
`benchmarks/results`，产物顶层带 `evaluation_type: "travel"`。

外部后端臂的口径：reader、判分与差旅槽位指标与自研臂完全一致，只有"证据来源"
不同；后端不可用（凭据缺失、网络不通）时该臂在报告里记 `skipped` 并写明原因，
**不写 0**；外部后端不返回会话级映射，`evidence_recall` 恒为 `null`。

## 策略进化与训练（RSI）

只读：`GET /api/rsi/policy?scope=`、`/api/rsi/events?scope=&limit=`、
`/api/rsi/traces?scope=&labeled=&page=&page_size=`（服务端分页，默认 40、最大 200，返回
`{scope, available, items, total, page, page_size, pages}`；`limit` 仅作兼容别名，等价于
`page_size`，超过 200 直接 400；同一轨迹取最新一条标签，不会因多条反馈重复出现）、
`/api/rsi/traces/{trace_id}?scope=`、`/api/rsi/diagnostics?scope=`、
`/api/rsi/task-results?scope=`、`GET /api/training/cases?scope=&page=&page_size=&limit=`
（同样在 SQL 层分页：`total` / `replay_ready` 都是过滤后的真实总数，不受旧 `limit=200`
截断；该接口只返回已标注样本）、
`POST /api/training/sandbox`（回放 + 门禁，**永不激活**，返回 `activated: false`）。

写：`POST /api/rsi/feedback`、`POST /api/training/labels`（`relevant_ids` 必须由
调用方显式提供并记录 `labeled_by`，服务端不做任何自动标注）、`POST /api/rsi/rollback`、
`POST /api/training/import-eval-case`（把评测产物的一行变成可回放轨迹：请求体
`{run_id, scope, row_index?, case_id?, query?, top_k?, repo?}`，后端按行字段
`query → question → prompt → case.query → task.query` 派生查询（显式 `query` 优先），
用控制台自己的记忆库跑一次 RSI 检索写出真实轨迹，并记 `rsi_events` 事件
`eval_case_imported`（只存 `query_sha256`，不存查询正文）；响应
`{trace_id, scope, query, top_k, hits, source: {run_id, row_index, case_id}, needs_label: true}`。
它**绝不**写 `relevant_ids`，标签仍须在标注工作台人工确认；未知 run 或越界行返回 400）。

任务（`--allow-jobs`）：`POST /api/rsi/evolve`、`POST /api/rsi/meta-compare`
（`models: true` 额外需要 `--allow-models`）。两者都以 `JobManager.launch_callable`
后台执行并立即返回任务快照。

## 操作审计

`GET /api/audit?page=&page_size=&action=&scope=&status=`（只读能力）返回
`{available, items, total, page, page_size, pages}`，行字段为
`id / created_at / actor / action / method / path / scope / status / ok / duration_ms / detail`。
`actor` 为 `token:<sha256(bearer)[:8]>` 或 `local`；`action` 由方法与路径派生
（如 `governance.forget`、`eval.jobs.cancel`，未知路径记 `http.<method>`）；`scope` 取请求体
JSON 的 `scope`（请求体 ≤64 KB 时）或查询串；`detail` 在 `status >= 400` 时记录错误摘要。
审计库只追加，写入失败只记 warning，绝不影响请求。

## 数据集与清单

`GET /api/datasets`、`GET /api/datasets/{key}/files?path=&depth=&limit=`、
`GET /api/datasets/{key}/preview?path=&limit=`（>32 MB 只返回元数据与 CLI 提示）、
`GET /api/manifests`、`POST /api/manifests`、`PUT /api/manifests/{manifest_id}`、
`POST /api/manifests/{manifest_id}/distractors`、
`GET /api/manifests/{manifest_id}/export`。清单写入只落在
`benchmarks/coding/manifests/`，并由 `manifest_validator` 按 v1 规则校验
（控制台不 import `benchmarks.*`）。

## 前端工程检查

前端是零构建、零 CDN 的原生 ES Modules，仓库内提供两个零依赖 Node 脚本：

```powershell
node tools/frontend_check.mjs   # 相对 import 可解析 + 具名导出齐全 + ESM 语法 + 路由契约
node tools/frontend_smoke.mjs   # DOM 桩 + fetch 桩：每个视图 render 必须返回带子节点的元素
```

`tests/test_console_frontend.py` 会在 `node` 可用时自动跑这两个脚本（否则 `pytest.skip`）。
注意 `node --check file.js` 对带 ESM 语法的 `.js` 会静默通过，脚本因此改用
`vm.SourceTextModule` 显式按 ESM 解析。

## 完整证据组合（内核模块）

`dmsa.memory.kernel` 下新增一组纯函数模块，只决定"这次交付哪几条证据、按什么顺序、
边界说明写什么"，不改写原文、不改写既有 `score`、不新增 HTTP 参数。当前未接入公共
检索路径，删除这些模块即可回退。

- `dmsa.memory.kernel.evidence_sets.select_sets(candidates, *, specs=(), budget=DEFAULT_BUDGET, registered_groups=None, aliases=None, conflict_inputs=(), valid_at=None, prefer_revision=None, duplicate_threshold=0.93, max_group_width=4, max_candidates=64, allow_partial=True, annotate_missing=True) -> SelectionPlan`
  在给定字符/token/条数预算下选出能共同支撑完整结论的证据组合。返回 `SelectionPlan`：
  `groups`（组与成员）、`order`（交付顺序）、`rendered`（最终正文）、`covered_facets`
  与 `missing_facets`（子问题覆盖）、`exclusions`（排除原因）、`degraded`（降级说明）、
  `delivered`、`annotation`（覆盖边界说明）、`diagnostics`。
- `dmsa.memory.kernel.evidence_render.validate_rendered(rendered, plan) -> RenderReport`
  复核裁剪之后的最终正文：来源头、必要原句、否定与限制原句、降级边界说明、覆盖边界
  说明是否仍可见；任一缺失即给出原因并标记残缺组。
- `dmsa.memory.kernel.evidence_render.repair_rendered(rendered, plan, report) -> (str, RenderReport)`
  撤掉被裁坏的成员整块（不改写原文），给因此失去同批前提的幸存成员补边界说明。
- `dmsa.memory.kernel.evidence_adapter.candidates_from_messages(records, specs=())`
  把上游已核验的消息记录适配成候选：搬运字段，并从正文派生核心原句与否定限制原句。
- `dmsa.memory.kernel.evidence_exact.exhaustive_reference(candidates, ...)`
  小候选池下的离线穷举参照（≤16 组），用于核对在线贪心没有明显跑偏。
- `dmsa.memory.kernel.evidence_baseline.ranked_baseline / dedup_baseline /
  diversity_baseline`：等预算对照用的逐条基线，与组合算法共用同一套渲染与计费口径。

数据结构：`EvidenceCandidate`、`FacetSpec`、`EvidenceBudget`、`EvidenceGroup`、
`Exclusion`、`DegradedMember`、`SelectionPlan`、`MemberCheck`、`RenderReport`，
异常统一为 `EvidenceSetError`（继承 `CodingMemoryValidationError`）。

第二阶段（影子实验，默认关闭，不接生成模型）：

- `dmsa.memory.kernel.evidence_proposal.parse_proposal(payload, allowed_ids, *, max_group_width=4) -> SetProposal`
  解析模型回包并记录结构性问题（多余字段、错类型、空组、重复编号、越权编号、组宽）。
- `dmsa.memory.kernel.evidence_proposal.validate_proposal(proposal, candidates, *, submitted_revision=None, current_revision=None, known_version=None) -> ProposalDecision`
  核对时序、可见性、同源复述、表版本与表对象，返回 `shadow_only` / `reject` / `discard`。
- `dmsa.memory.kernel.evidence_shadow.run_shadow(payload, *, candidates, formal_order, formal_text, submitted_revision=None, current_revision=None, known_version=None, mode="off", case="", authorized=True, expired=False) -> ShadowRecord`
  影子通道。`mode="off"` 时不解析回包、不建任务、不出站；开启时只产出隔离记录，
  `applied` 恒为 `False`，撤权、回包过期与版本落后均直接丢弃。`counters()` 返回影子侧计数。
- `dmsa.memory.kernel.evidence_integration.hit_to_candidate(hit, specs=())` /
  `candidates_from_hits(hits, specs=(), *, visible_ids=None, active_ids=None)`
  把真实检索命中还原成候选（读回来源头的 message / chars / rev / date）。
- `dmsa.memory.kernel.evidence_integration.build_evidence_block(candidates, *, specs=(), budget=DEFAULT_BUDGET, registered_groups=None, valid_at=None, prefer_revision=None, repair=True) -> EvidenceBlock`
  05 的接线入口：选出证据组合、渲染并复核，返回 `plan` / `text` / `report`。

## 模型网关：连接、测试与发布

控制台「运维 → 模型网关」管理文本模型与向量测试。当前可以分配反馈融合、策略解释、横评回答和横评裁判。横评在对应模型栏填 `@gateway`，创建实验时锁定配置版本与服务地址，重试复用。此锁定不保证远端同名权重不变，网关评测总 Token 数暂记未知。其余任务的推荐只用于选型。业务仍需启用原有功能，分配不会自动开启静态融合之外的流程。策略选择保留原决策服务。

1. 在控制台与业务进程启动环境中设置相同的 `DMSA_GATEWAY_DB` 绝对路径。默认共用当前用户的 `~/.dmsa/model-gateway.sqlite`，不同信任范围务必使用不同文件。只允许可信用户修改配置库。
2. 每个进程配置相同的 `DMSA_GATEWAY_LAB_URL`，其中 LAB 可替换为大写字母开头的连接名。本机 Ollama 填服务根地址，OpenAI 兼容接口填含版本前缀的地址。远程地址要求 HTTPS。
3. 有认证时通过 `DMSA_GATEWAY_LAB_KEY` 提供密钥。也可不设该变量，改设 `DMSA_GATEWAY_LAB_KEYRING=1` 并用控制台保存到本机系统凭据库。仅支持 keyring 的 Windows、macOS、SecretService 原生后端。进程必须能访问同一凭据服务。不要在共享或不可信的会话输入密钥。
4. 安装 console 扩展，使用既有控制台的 `--allow-writes --allow-models` 选项。先发现模型或手填 ID，再进行真实测试，确认费用与数据去向后发布。发布后的下次业务调用读取新版本。选择「沿用原配置」恢复旧路径。测试和业务请求可能计费。

| 控制台路径 | 方法 | 用途 |
| --- | --- | --- |
| `/api/gateway` | GET | 已登记模型、历史版本、最近业务调用回执 |
| `/api/gateway/discover` | POST | 用 connection 和 protocol 查询服务模型列表，需要模型权限 |
| `/api/gateway/credential` | POST | 将 connection 和 secret 绑定至系统凭据，需要写和模型权限 |
| `/api/gateway/register` | POST | 写入连接名、协议、模型 ID、类型、超时、输出上限与维度，需要写权限 |
| `/api/gateway/test/{mid}` | POST | 发送 messages 或 input 数组并验证响应，需要写和模型权限 |
| `/api/gateway/publish` | POST | 提交 feature、model 与基础版本 base，需要写和模型权限。模型编号 0 恢复旧配置 |

文本支持 openai、responses、anthropic、gemini 和 ollama，向量测试支持 openai 和 ollama。发现只取首次列表响应。向量测试不会修改记忆索引。不同进程需自行保证连接别名指向相同服务。最近回执只代表一个已完成的调用，不代表所有实例已同步。
