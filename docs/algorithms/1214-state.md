# 1214 失效传播与历史一致性（05 方向）· 算法设计与实现

状态：规则版已交付，2026-12-15 复核后补齐三处缺口（来源根规则、必备用例的直接测试、读写开销指标）。默认全部关闭；五个方向各一个开关（`SearchPolicy` 字段，环境变量
`DMSA_FEATURE_<NAME>` 读取），05 同时负责公共读取路径的接线与最终集成。全部数字来自
本地临时库、合成语料与 06 的成对题回放，`official_score: null · 本地代理指标`。

## 1. 问题

一条记忆被交付时，系统要能回答它**此刻**在这个作用域、这个有效日、这个已知版本下
还能不能作现状：依据是否仍完整、是否被更正或撤销、是否仍在有效期内、是否与查询语境
冲突。原实现只在事实索引覆盖的几种句式上做同键取代，切片、普通原文行与派生条目各走各的。

12 项要求对应到本实现：支持/依赖关系表示（§3）、下游识别与多级传播（§4）、独立依据保护
（§4.1）、四态区分（§2）、循环/重复/范围控制（§4.3）、当前与历史查询（§5）、未来信息
隔离（§5）、权限与作用域隔离（§5）、多路径一致（§6）、持久化与重启一致（§7）、统一证据
状态接口（§8）。

## 2. 证据状态定义与转换

四态（`dmsa.memory.SupportState`）：

| 状态 | 含义 | 能否作现状交付 |
|---|---|---|
| `supported` 有效 | 自身成立；若登记了依赖，至少有一组依据完整 | 是 |
| `pending` 待补 | 登记了依赖但没有任何一组完整，且不构成争议 | 否（宁可不交付） |
| `disputed` 争议 | 存在一组依据，其成员全部有效或争议，但没有一组全部有效 | 是，来源头加 `[disputed]` |
| `withdrawn` 撤销 | 不可见、已过期、被取代、被撤回、被显式撤销、信任已淘汰 | 否 |

自身判定按固定顺序短路（事实 `support_eval.fact_intrinsics`，原文行
`support_lines.line_intrinsics`，二者同序）：可见性（版本上限、作用域）→ 显式撤销 →
事件账本 `revoked` → 01 的可见断言（被取代/撤回/例外窗口/语境冲突）→ `stale` / `uncertain`
→ 有效期 → 01 的带条件断言（豁免同键取代）→ 同键现行与并列矛盾。原文行把「事件账本 /
有效期 / 同键现行」换成：主体状态（已取消 → `revoked`，被更新的状态行取代 → `superseded`）
与自述有效期（`support_validity`，窗口已过或未开始 → `outside_validity`）。

原因码（`SupportVerdict.reason`）直接取自身判定的原因，登记了依赖的结论取派生结果
（`supported` / `contested` / `support_lost`）。`successors` 给出取代它的现行断言。

## 3. 依赖与支持关系的表示

节点统一编址（`support_nodes`，字段间 U+001F）：`fact|scope|mid|body`、`chunk|scope|chunk_id`、
`line|scope|mid|body`、`claim|scope|claim_id`（预留给 01）。ID 自带作用域，跨仓库迁移登记的
边可以指向来源作用域的节点，解析时按节点自己的作用域读取。

一条**完整理由**是一个组（`support_groups` + `support_members`）：组内成员全部必需，同一结论
登记多个组即「组间任选」。只有两类依赖进入正式图：`system`（合并/迁移账本读成的隐式组，
每个来源各成一组）与 `explicit`（有原件可追溯的显式引用）。两段文字相似不构成依赖；没有
登记依赖的普通原文按自身状态判定，不算无依据。

**来源根与转载**：每个组记录它所依据的来源根（`root`，缺省就是前提本身）。一组可用，当且仅当
它声明在前提之外的来源根都仍然有效——与原件共用一个根的转述，在原件撤销后不能再单独支撑结论
（设计演示表第 3 行：P 被撤销后 P2 不能单独支撑）。程序无法从文字相似证明同源，所以同源只认
登记时的声明；没有声明的两行按各自的来源处理。来源根与前提一样必须真实存在于该作用域。

依赖的来源有三条，都不需要模型：

1. 原文里的显式因果引用（`support_citations`）：使用者消息里独占一行的
   `This is because …` / `这是因为 …`，按「and / 且」拆成子句，每个子句都要能在本作用域、
   引用写入时已知的消息里逐字找到。任何一环对不上就整条放弃；
2. 调用方登记：`CodingMemory.register_support(user_id, conclusion, premises, origin=…)`；
3. 合并 / 迁移账本的隐式组（只进读取路径；累加器与全量重算只覆盖正式登记图，见 §10）。

## 4. 失效传播机制

### 4.1 结论的推导规则

读取时从种子节点向上取前提闭包（`support_load.load_graph`），逐批加载自身判定与可见依赖组，
求最小不动点（`support_eval.solve` / `derive`）：

- 自身已撤销或争议 → 直接取自身（撤销与争议不可被依赖组改写）；
- 先剔除来源根已失效的组（同源的转述不算独立支持），只在剩下的组里判断；
- 存在一组全部成员有效 → `supported`，记录完整的组号；
- 否则，若存在一组全部成员有效或争议 → `disputed`；
- 否则 → `pending`。

**独立依据保护**：组间任选。结论 C 有两组依据 (P 且 T) 或 (A)；T 被撤销后 (P 且 T) 不再
完整，但 (A) 完整，C 仍是 `supported`。只有两组都不完整时才退到 `pending`。

### 4.2 直接与多级传播

前提失效沿「前提 → 依赖它的结论」逐级传导：T 撤销 → C 失去一组 → 若 C 因此不再是
`supported`，以 C 为前提的上层结论 F 也失去依据。循环引用在初值取待补后不能自证，结果
收敛到 `pending`；重复入队由队列去重吸收。

### 4.3 范围控制

- 邻域上限 `MAX_NODES = 2048`：超出后余下节点一律按待补处理——宁可不交付，也不在没看清
  依赖的情况下猜一个结论仍然成立（只影响读取路径，§10）；
- 一个组最多 16 个成员（`MAX_MEMBERS`），超过说明调用方把整段对话当成了一条理由；
- 增量同步的下游闭包超过 `MAX_AFFECTED = 4096` 时退回整图，结果一致；
- 检索路径上闸门核对的是切片**承载的断言行**，不是整段文字。

## 5. 时间、版本、作用域与未来信息

`SupportContext(scope, valid_at=None, known_rev=None, claims=False, query="")`：

- `valid_at` 是事实有效日（空 = 今天）；有效期左闭右开，`valid_until > day` 才在期内；
- `known_rev` 是已知版本上限（空 = 不限制）。依赖边带写入版本：`known_rev` 起可见、
  `revoked_rev` 起不可见；显式决定带版本；状态行按写入版本登记。后来才写入的撤销、依赖、
  状态不进入更早的回看——**未来信息不污染过去**；
- 作用域：节点 ID 自带作用域，调用方只能问自己作用域内的节点，`groups` / `roots` /
  `successors` 只含调用方作用域内的节点；别的作用域的节点直接判不可见，不读任何数据；
- HTTP 回看：`valid_at` 只在 `support_state` 打开时参与切片判定（事实层本来就有）。

## 6. 公共读取路径：所有返回记忆的入口

核对过的入口（默认开关全关时逐项与原行为一致，见 `tests/test_feature_switches.py`）：

| 入口 | 文件 | 05 的接入点 |
|---|---|---|
| 通用检索（内部 `CodingMemory.search`） | `coding/search_flow.py` | 候选阶段 `_gated_candidates` → `policy_gate`；扩展阶段 `_extend` 再核对；末尾 `merge_fact_hits` |
| 证据装包（邻居/关系扩展、稠密通道、判别器带入的候选） | `coding/evidence_pack.py` | 装包前 `policy_gate`；`prepare_rows` 把收窄落到行；`select_order`（03） |
| 事实视图（HTTP Search 的事实层） | `kernel/views.py` | `current_fact_hits`：补入 + 有界补位 + `gate_fact_hits` |
| 统一核验接口 | `coding/support_api.py` → `kernel/support_state.py` | `resolve_support` |
| 历史回看 | 同上，带 `valid_at` | 同一判定，按有效日与版本重放 |
| 合并 / 迁移的派生条目 | `kernel/support_gate.py` | 来源全部不可用即不作现状（`DERIVED_ROLES`） |

闸门（`support_gate.gate_chunks`）的交付方式（`support_deliver`）：每一行都不是现状 → 整条
不交付，让位给后面的候选；只有一部分行过期 → **不删掉其余行**，收窄为剩余现行行的子区间
（来源头 `chars=S:E` 同步改写）或就地留一句不含原话的说明；争议行照常交付、说明加在来源头
一侧。**扩展前后、预算裁剪和最终返回前**各核对一次；先排除失效区间，再有界补位
（`FACT_BACKFILL = 4`、`MAX_FACT_HITS = 50`、`MAX_ADMITTED = 8`）。

开关分派（`support_policy_gate.policy_gate`）：`support_state` → `gate_chunks(claims=scope_revision>0)`；
只开 `scope_revision` → `scope_gate`（只核对 01 登记过的行）；都关 → `GateResult()`。
**两开关严格独立**：`support_state` 单开不读 01 的任何表；`scope_revision` 单开只按 01 的可见性生效。

### 6.1 与 01 的接线（`kernel/support_revision.py`）

01 的读取接口 `visible_claims(...)` / `revision_changes(...)` 按**不带日期**调用（带日期会把
无结束日的例外一律当在窗口内、藏掉一般规则），日期逻辑在这里前向补齐：REPLACE/RETRACT
的后继在有效日生效才算被取代；带真实起止日的例外落入窗口才算 `excepted`；可见但不在生效
区间 → `outside_validity`；不带语境可见而带语境不可见 → `context`。查询的条件维度
（「工作日」）由 01 的 `extract_guards(query)` 取得，有效日的月份并入语境。

01 的断言正文无句末标点，事实行与切片整行带标点，`claim_key` 统一定位键。`fact_hits` 对每个
(主语, 关系) 只取最新一档，所以被误排除的有效内容靠 `claim_candidates` 重新补入候选。
**只有带条件的可见断言豁免同键取代**，无条件断言照走 05 的规则。

### 6.2 与 02 的接线（`kernel/support_recheck.py`）

05 给 02 填候选标志：闸门笔记含 `[disputed]` → `disputed`；切片被收窄 → `superseded`；
再调用 02 的 `recheck_candidates(query, candidates, SqliteRecheckLookup(store, scope), …)`。
05 只消费 `MergeResult`：`superseded_ids` 让位；`extras`（切片按名次，更正排最前、其余接在
首轮之后；事实层装包后插入）；补查证据再过闸门；按定位键去重事实层与切片的同一句；排序缺口
（较新值排在较旧值后）调换；追加类只填空位、不挤掉首轮证据。

### 6.3 与 04 的接线（`kernel/support_locate.py`）

片长 > `SPAN_CHARS = 600` 才定位；锚点 = 与查询最相关的一句（`segment_text`，英文单词 +
中文二元片段计分，同分取靠前）；只认 `reason == "ok"`；收窄同步改写来源头 `chars=S:E`，
正文逐字等于原文；闸门已收窄的不再定位。

### 6.4 与 03 的接线（`kernel/support_sets.py`）

查询词派生子问题规格 `query_specs`（英文实词、数字、按虚词切开的中文词段，`required=True`）；
05 把带完整依据的结论登记为 `registered_groups`（依据切片不在候选时补入并过闸门）；
**只在候选条数 > top_k 或正文字符总数 > max_chars 时采用 `plan.order`**，否则保持相关度顺序
（03 的贪心在覆盖增益相同时先取更短的证据，直接当优先序会让首条变成更短但不对口的证据）；
已登记组由接线层保证成套（结论后紧跟缺的依据，取成员最少的一组）；03 自己的渲染格式不替换。

## 7. 持久化、重启与三实现互证

表（`kernel/support_schema.py`，随建库脚本创建，旧库打开时懒建）：`support_groups`、
`support_members`、`support_decisions`（只追加）、`support_status`、`support_current`、
`support_progress`。

- **读取不依赖任何缓存**：每次从事件账本与依赖登记重放，所以多条读取路径、多个进程、重启
  前后对同一事实得到同一结论；显式引用按 scope 惰性物化（幂等、可重放），只读连接物化
  失败时退回「只用已物化的依赖」；
- **三实现互证**：读取重放（`load_graph` + `solve`）、独立全量重算（`whole_graph` +
  `forward_chain`，与前者不共用加载与推导代码）、增量累加器（`sync_support`）。
  `tests/test_support_propagation.py` 在多级链的每一步要求三者逐节点一致；
  `CodingMemory.verify_support_index(user_id)` 比对累加器与全量重算；
- **增量累加器**（`sync_support`）：种子来自账本而不是写入钩子（事实看自身判定变化的指纹，
  依赖结构看整图指纹），沿反向索引取下游闭包，工作列表重算，只写变化的节点；状态与水位
  在同一事务内提交，中断后重跑得到同一结果。

## 8. 公共接口

```python
from dmsa.memory import CodingMemory, SupportContext, resolve_support

# 统一核验: 每个断言或片段在该上下文下是有效 / 待补 / 争议 / 撤销
verdict = mem.resolve_support("u", [node], valid_at="2026-12-15", known_rev=3, query="周末")[node]
verdict.state      # SupportState.supported | pending | disputed | withdrawn
verdict.visible    # 对该上下文是否可见
verdict.reason     # 原因码: superseded / revoked / outside_validity / conflict / support_lost …
verdict.groups     # 当前完整的依据组 (成员为节点 ID)
verdict.successors # 取代它的现行断言
verdict.current    # 能否作现状交付 (有效, 或带说明的争议)

mem.register_support("u", conclusion, [premise_a, premise_b], origin="explicit")  # 返回组号
mem.decide_support("u", node, "withdraw", decided_by="auditor")                    # 返回事件序号
report = mem.sync_support("u")          # {rebuilt, seeds, touched, changed, graph_nodes, overflow, elapsed_ms}
check = mem.verify_support_index("u")   # {consistent, mismatched, missing, extra}
```

`register_support` 的节点必须真实存在于该作用域（事实查 `temporal_facts`，切片查 `chunks`，
原文行必须是消息里完整的一行）；`decide_support` 占用作用域的一个新版本号（口径与 Add 相同），
自该版本起生效，更早的回看不受影响。入参不合法抛 `SupportError`（`DMSAError` 子类）。
没有新增 HTTP 参数、MCP 工具或评分口径；既有 `score` 不变。

## 9. 文件清单

| 层 | 文件 | 职责 |
|---|---|---|
| L1 内核 | `support_nodes.py` | 节点编址、`ClaimRules`、定位键 |
| | `support_schema.py` | 六张表 |
| | `support_store.py` / `support_groups.py` | 依赖组的读写、账本隐式组 |
| | `support_eval.py` | 四态、事实/切片自身判定、`derive` / `solve` |
| | `support_lines.py` / `support_rules.py` | 原文行判定；条款行与状态行文法 |
| | `support_validity.py` | 自述有效期文法 |
| | `support_citations.py` | 因果引用 → 依赖组；状态行索引 |
| | `support_load.py` | 邻域加载 |
| | `support_state.py` | 统一核验入口 `resolve_support` |
| | `support_gate.py` / `support_claims.py` / `support_deliver.py` | 读取闸门：输入侧、交付 |
| | `support_policy_gate.py` | 开关分派、事实视图补入与补位、01-only 路径 |
| | `support_revision.py` | 01 接线 |
| | `support_recheck.py` | 02 接线 |
| | `support_locate.py` | 04 接线 |
| | `support_sets.py` | 03 接线 |
| | `support_progress_store.py` / `support_propagate.py` / `support_rebuild.py` / `support_verify.py` | 累加器、增量同步、独立重算、互证 |
| L1→L2 | `coding/support_api.py` | `CodingMemory` 上的五个公共方法 |
| L2 接线 | `coding/search_flow.py`、`coding/evidence_pack.py`、`kernel/views.py`、`coding/truncate.py` | 检索、装包、事实视图 |
| 清理 | `coding/storage_write.py` | `delete_scope` 主清单与懒建表探测组 |
| 对照工具 | `tools/support_policy_report.py` | 停用策略 / 传播成本 / 读写开销的可复算报告 |

每个源文件 ≤ 300 行。

## 10. 性能与传播成本对照

合成依赖图（每层 width 个结论，每个结论依赖下一层两个节点，合取）：局部拓扑的环只在
4 宽的块内，交叉拓扑横跨整层并每三个结论加一个替代组。全部走公共入口，取 5 次中位数。

**准确性**（随机撤销 1–6 个根，12 轮，真值 = 独立全量重算）：

| 图 | 结论核对数 | 仍有效 / 应停 | 全停 误停 | 全部来源失效才停 漏停 | 分组（增量索引）误停 / 漏停 |
|---|---:|---:|---:|---:|---:|
| 交叉 20×10 | 2400 | 1371 / 1029 | 1371 | 1021 | 0 / 0 |
| 交叉 40×20 | 9600 | 5426 / 4174 | 5426 | 4167 | 0 / 0 |

「全停」把所有仍有效的结论都停掉；「全部来源失效才停」几乎从不停止（漏掉 99% 以上应停的
结论）；分组规则与独立全量重算逐节点一致，`verify_support_index` 在五个图上全部一致。

**成本**（一次撤销后同步；触达数 = 进入重算的节点数）：

| 图 | 节点 | 撤销位置 → 触达 | 增量同步（含落盘） | 整体重算 + 落盘 |
|---|---:|---|---:|---:|
| 局部 20×10 | 220 | 根 38 · 中 18 · 顶 1 | 6.3–6.9 ms | 5.2–5.3 ms |
| 交叉 20×10 | 220 | 根 150 · 中 51 · 顶 1 | 7.2–7.7 ms | 5.7–5.8 ms |
| 局部 40×20 | 840 | 根 78 · 中 38 · 顶 1 | 23.3–24.7 ms | 20.5–20.8 ms |
| 交叉 40×20 | 840 | 根 528 · 中 147 · 顶 1 | 25.0–27.4 ms | 22.6–23.2 ms |
| 局部 60×36 | 2220 | 根 142 · 中 70 · 顶 1 | 69–75 ms | 60–65 ms |

**结论（负面结果，如实报告）**：准确性相当，但局部更新**没有**成本优势——即使只触达 1 个
节点，增量同步仍是「整体重算并落盘」的 1.1–1.4 倍。全部数字可用
`tools/support_policy_report.py`（`--quick` 只跑最小规模）逐行复算。原因是本设计不设写入钩子：要找出哪些
节点的自身判定变了，必须逐节点重算，这部分固定开销与触达数无关；提交只占 0.5–0.8 ms。
按设计判据（「只在准确性相当且局部更新有成本优势时维护复杂索引」），**累加器不在写入
路径上维护**：`sync_support` 是显式调用的可选能力，读取路径从不读它。累加器的实际用途是
审计视图（`support_current` 一张表读完当前坐标）与互证，不是性能装置。

**读写开销**（同一脚本，30 条短消息的语料）：

| `support_state` | Add P50 / P95 | Search P50 / P95 | 写后首次检索 P50 / P95 | 首次检索结果 | support 表 | 库 |
|---|---:|---:|---:|---|---:|---:|
| 0 | 1.17 / 1.44 ms | 2.57 / 2.76 ms | 2.62 / 4.11 ms | 被取消的旧政策照旧交付 | 0 B | 623 KB |
| 1 | 1.33 / 4.65 ms | 3.00 / 3.19 ms | 6.22 / 9.25 ms | 旧政策不再交付 | 3.8 KB | 631 KB |

05 不在写入路径上做任何事，Add 延迟开关前后相当（开启后的 P95 是一次离群值）。**写后可见**是
「下一次检索即可见」：取消写入后的第一次检索就不再交付旧政策，代价是这一次检索多付惰性物化
（因果引用与状态行扫描）约 3.6 ms。额外存储是 support 各表的逻辑字节，全关时为 0。

读取路径开销：开发集 46 个检索点的延迟中位数 3.35 ms（全关）→ 4.49 ms（01+05）→ 5.05 ms
（全开）；上下文长度 295 → 279 字符/次。单节点回放与它的上游闭包成正比（局部图 2.9 ms，
2220 节点交叉图 36 ms），只有登记过依赖的节点才走这一步，普通切片只做自身判定。

对照中顺带修掉一个潜在缺陷：增量同步原先借用读取路径的邻域加载器，继承了 2048 节点的
邻域上限——2220 节点的图上一次决定后有 2079 个节点（其中 2078 个实际有效）被写成了待补。
读取路径不消费累加器，所以检索结果不受影响，但 `support_current` 的读数与
`verify_support_index` 会报不一致。现已在整图同步时显式放开上限，并去掉对依赖组的三倍
重复解析（增量同步从 9–11 ms 降到 5.6–6.7 ms @220 节点）；回归测试
`test_index_does_not_inherit_the_read_path_neighborhood_limit`。

## 11. 验证

~~~powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m pytest tests -q -p no:cacheprovider                       # 全量, 含覆盖率门禁
& $py -m ruff check src/dmsa/
& $py -m mypy src
~~~

- 05 专属：`test_support_state.py`、`test_support_groups.py`、`test_support_propagation.py`、
  `test_support_rules.py`、`test_validity_window.py`、`test_derived_support.py`；
- 来源根与索引：`test_support_roots.py`（3 项）、`test_support_index_lag.py`（1 项）、
  `test_support_stop_policies.py`（停用策略对照的回归，2 项）；
- 接线：`test_scope_wiring.py` + `test_scope_wiring_rules.py`（01，14 项）、
  `test_recheck_wiring.py`（02，10 项）、`test_span_wiring.py`（04，7 项）、
  `test_sets_wiring.py`（03，5 项）、`test_feature_switches.py`（开关独立、默认关闭、
  关闭恢复原行为、清理注册，10 项）；
- 结果见交付汇报（本文件末尾「验证结果」）。

覆盖到的场景：基础事实正常有效 / 被更正 / 被撤销；单级与多级依赖失效；同一结论多个独立
依据；部分依据失效；冲突证据；循环依赖与重复传播；当前时间查询；历史版本回看；未来信息
隔离；不同用户与作用域隔离；持久化与重启一致；多检索路径一致；HTTP 与内部接口一致；
实验开关与回退；原有功能回归；性能开销与传播成本；ruff 与 mypy。

### 11.1 几个例子

**多级失效传播**：P = `The employee policy allows business class for senior employees.`；
T = `I am travelling to Berlin next week.`；A = `The director approved business class for this
trip.`；C = `I can book business class for this trip.`（引用行 `This is because P and T.` 登记一组，
另有一组引用 A）；F 依赖 C。撤销 A → C 仍 `supported`（P 且 T 完整），F `supported`。
再写入 `The employee policy was cancelled last week.` → P `revoked` → C `pending`（两组都不
完整）→ F `pending`：检索订票问题时 C 与 F 都不作现状交付。恢复 A → C、F 回到 `supported`。

**独立依据保护**：只撤销 T → (P 且 T) 不完整，(A) 完整 → C 仍是 `supported`。
反例对照「任一上游失效就停」规则：同一情形下它把 C 判成 `pending`（`test_stop_policies_differ_only_where_they_should`）。

**同源转述**：C 另登记一组 (T, P2)，并声明 P2 的来源根是 P。撤销 P 与 A 后，(P 且 T) 不完整，
(T, P2) 的来源根 P 已失效，C 是 `pending`——转述不能单独支撑。对照：没有声明同源时 (T, P2) 算
独立的一组，C 仍 `supported`（程序不能从文字相似断定它是转述）。

**复述旧规定不能恢复**：政策被取消后再写一遍换了措辞的条款，它仍因主体已取消而不作现状；只有
明确的恢复记录才让它回来。逐字重贴同一条消息会被写入门控的近重过滤拒绝。

**续期（06 的 D6）**：`My gym membership is valid from 2020-01-01 until 2024-12-31.` 之后写入
`… is valid from 2026-03-01 until 2027-03-01.`。两句都不在事实抽取器的句式里（`temporal_facts`
0 行），原先闸门无从核对。现在自述有效期的行在开关打开时参与核对：旧行 `outside_validity`
不交付，新行保留；`valid_at=2022-06-01` 时交付旧行、不交付尚未开始的新行。

## 12. 实验功能：启用、关闭、回退

| 开关 | 环境变量 | 档位 | 作用 |
|---|---|---|---|
| `support_state` | `DMSA_FEATURE_SUPPORT_STATE` | 0/1 | 05：证据状态闸门、统一核验进入检索路径 |
| `scope_revision` | `DMSA_FEATURE_SCOPE_REVISION` | 0/1 | 01：可见断言进入闸门、事实判定与事实视图 |
| `recheck` | `DMSA_FEATURE_RECHECK` | 0/1 | 02：首轮证据露出线索时做一次只读补查 |
| `evidence_sets` | `DMSA_FEATURE_EVIDENCE_SETS` | 0/1 | 03：装不下时按完整证据组合选取 |
| `source_span` | `DMSA_FEATURE_SOURCE_SPAN` | 0/1 | 04：长切片定位到与查询相关的区间 |

全部默认 0。显式传入的 `SearchPolicy` 不受环境变量影响；`CodingMemory` 未收到策略时经
`dmsa.memory.kernel.features.load_policy` 读取。关闭任一开关即恢复原路径（逐项有测试）。
`/status` 的 `features` 字段给出实例实测到的档位。

回退：五个开关都是纯新增路径，关到 0 即回到原行为；`support_*` 表留在库里不影响旧行为。
按作用域清理时一并删除：`support_*` 六张表、`fact_support`、`fact_status_events`、
`scope_claims`、`scope_overrides`、`observation_status`、`observation_status_events`、
`rule_verification`、`memory_consolidations`、`memory_transfers`（原先漏登记，同一请求 ID
重新写入会继承旧状态）。

## 13. 给 06 的触发条件与复测命令

**各开关在黑盒 Add/Search 下何时介入**（06 的 D2 要求产品侧给出）：

| 开关 | 触发条件 | 本批开发题 |
|---|---|---|
| `support_state` | 候选里有：事实索引收录且过期/被取代/被撤销的事实；带显式因果引用的结论；条款行的主体被状态行取消；**自述有效期**的行（`is/was valid from … until …`、`valid until …`、`applies until …`、`is effective from … until …`、`takes effect from …`；`有效期自 … 至 …`、`有效期至 …`、`自 … 起至 … 止有效`） | 生效：改对 3 对 |
| `scope_revision` | 01 的断言文法**只覆盖中文**（工作日/周末偏好、显式金额修订、带起止日的例外）；英文句子 01 不登记断言 | 英文题不触发 |
| `recheck` | 首轮候选露出「明确更正 / 跨范围更新 / 未决冲突」线索，且补查结果能通过闸门 | 首条有效 +1，成对不变 |
| `evidence_sets` | 候选条数 > `top_k`，或正文字符总数 > `max_chars`（默认 120000，黑盒下几乎不触发）；或有带完整依据的结论 | 首条有效 +1 |
| `source_span` | 单片长度 > 600 字符 | 成对不变 |

要补的题：01 用中文题面；03 把 `top_k` 压到 2–3 或写入长切片；04 写入 > 600 字符的通知；
05 的显式撤销与依赖登记没有黑盒接口，只能经因果引用行（独占一行 `This is because …`）构造。

交给下一位 Agent 的样本路径：`tests/support_state_support.py`（订票场景：出差、政策、特批、带两行
引用的结论）、`tests/test_support_roots.py`（同源转述）、`tests/test_validity_window.py`（续期）、
`tools/support_policy_report.py`（对照报告）。回放输出一律写在仓库外，不覆盖 06 的
`benchmarks/results/memory-api-eval-1214/`。

~~~powershell
$py = ".\.venv\Scripts\python.exe"; $env:PYTHONPATH = (Resolve-Path .\src).Path
& $py -B -m benchmarks.memory_api.replay --arm core_01_05 --out-dir <dir>
& $py -B -m benchmarks.memory_api.replay --arm full --out-dir <dir>
& $py -B -m benchmarks.memory_api.replay --arm core_01_05 --suite confirmation-extra --out-dir <dir>
& $py -B -m benchmarks.memory_api.replay --arm core_01_05 --suite confirmation --out-dir <dir>
~~~

候选配置：**`support_state` 与 `scope_revision` 一起开**。归档的中文诊断样例上，只开 05 时
带条件的偏好查询会变差（「工作日饮品偏好」从咖啡变成空），接上 01 才改对（§16）；开发集
偏英文，看不出这一点。02/03/04 在开发题上只动首条有效，成对指标不变，建议 06 在真实语料
上分别比较开与关后再定默认值。

## 14. 与原设计方案的差异

1. **不设写入钩子**：失效检测来自账本（事件账本、依赖边版本、状态行版本），任何写入路径
   （含别的进程、直接改库）之后下一次读取都能追上。代价是累加器没有成本优势（§10）；
2. **累加器只覆盖正式登记图**：合并/迁移的账本隐式组只在读取路径解析；累加器与全量重算
   不含它们；
3. **读取路径不消费累加器**：回放保证多路径、多进程、重启一致，也保证 `valid_at` /
   `known_rev` / 查询语境任意组合下结果正确；
4. **显式决定占用新版本号**（口径与 Add 相同），而不是挂在写入事件上；
5. **交付方式是收窄与就地占位**，不删除原话也不在正文区插标注——来源头 `chars=S:E` 必须精确
   指向交付的正文；
6. **01 按不带日期调用**，日期逻辑前向补齐；查询月份并入语境；
7. **03 只在装不下时采用方案**；子问题规格由查询词派生；渲染格式不替换；
8. **04 只认 `ok`**，单片预算 600；
9. **自述有效期只认明确谓词**：`runs / lasts until` 兼有「生效至」与「举行」两种读法，
   一律不认，避免把带区间的过去事件当成过期规则；
10. **同源只认登记时的声明**（`root`），不从文字相似推断；没有声明的两行按各自的来源处理；
11. **清理注册补了十张表**（§12）。

## 15. 待联调、风险与建议

- **抽取覆盖度是主要缺口**。未见确认集上三组同为 4/8：`My dog is named Rex` → `… Bella now`、
  `My passport expires in 2030` → `… now expires in 2035`、牙医预约改期——主语相同的取值
  更替，谓语（is named / expires in / is on）不在事实抽取器的句式里，事实、条款、状态、
  自述有效期四条规则都碰不到；`costs 20 per month from … until …` 这类带窗口的状态陈述同理。
  扩抽取器等于改默认路径上所有人的行为，需要单独立项决定，不在 05 的开关范围内；
- **01 文法仅中文**，英文语料上 `scope_revision` 无效；只开 05 时带条件的断言仍会被同键
  最新取值取代（周末喝茶 → 空），接上 01 才恢复；
- **03 的完整子问题规格**需要模型或领域词典，检索管线里只能得到查询词；
- **累加器**不是性能装置（§10）；
- 02/03 开启时补查净增证据率略降（0.20 → 0.14–0.17）；02 的 P95 尾延迟在小样本上不稳定
  （上一轮 10.4 ms，本轮 7.5 ms，与核心组合的 7.7 ms 相当），需在真实语料上复测；
- **未见确认集已被看过**：为汇报失败原因读了明细，之后未改任何规则；06 应把它视为已见；
- 真实模型效果、延迟与费用未测。编码记忆流程（AGENTS.md）在复核阶段经 stdio 协议补做：
  检索 0 条相关并如实反馈，写入 2 条经验并确认可检回；**开工前的那次检索没有做**（当时工具未
  注册到会话），这一点属于流程瑕疵；
- `cf-confirm-two-hobbies`（问跑步时间把下棋日期一起返回）是选取/判分口径问题，不属于
  有效性，未处理。

## 16. 验证结果（2026-12-15）

| 检查 | 结果 |
|---|---|
| 全量 `pytest tests`（含覆盖率门禁 80%） | **2964 passed**，覆盖率 90.18%，退出码 0 |
| `ruff check src/dmsa/` | All checks passed |
| `mypy src` | no issues found in 305 source files |
| 对照工具与新测试 | `tools/support_policy_report.py` 与新增的四个测试文件全部通过 |
| 源文件行数 | 无文件超过 300 行 |
| 定向回归（05 内核 + 四个方向的接线 + 时序/条件/补查/定位/组合） | 262 passed |

三个阶段分开说：

1. **模块测试通过**：上表；
2. **公共接口接通**：06 回放器的八个实验组都能经 `POST /add` / `POST /search` 跑通，接口
   失败 0、空返回 0、越权 0、重复来源 0；`/status` 报出各开关的实测档位；
3. **联合评测的收益**（本地代理指标，小样本，不做显著性结论）：

| 套件 | 基线 | 01+05 | 全开 | 说明 |
|---|---|---|---|---|
| 开发集 22 题 / 48 点（含 04 新增的长文本题） | 14/22 · 逐点 33/48 · 旧值 7/48 | 17/22 · 37/48 · 旧值 3/48 | 17/22 · 37/48 · 首条 39/48 | 改对 3、改错 0；收益全部来自 `support_state` |
| 续期确认集 2 题 | 0/2 | 2/2 | 2/2 | 关掉 05 的消融组 0/2 |
| 未见确认集 8 题 | 4/8 | 4/8 | 4/8 | **无差异**，见 §15 |
| 归档中文诊断样例 7 组 / 34 次检索（按含义核对目标来源） | 20/34 | 33/34 | — | 只开 05 仍是 20/34，见下 |

开发集在复核期间被 04 扩充了一道长文本题（三组都通过），分母从 21/46 变成 22/48。

**归档中文诊断样例**（`docs/note/1214创新方向/probes.json`，只走 `POST /add` 与 `POST /search`）：
这是唯一能端到端看出 01 与 05 协作的回放——01 的断言文法只认中文，开发集偏英文所以看不出。
01+05 改对了：工作日 / 周末偏好不再串（工作日 → 咖啡、周末 → 茶）；牛奶更正不再误伤周末；
现行城市问法从巴黎变成柏林；2025 年起的国内住宿上限给 600 元且不混入海外金额。
唯一未命中的是 software 组的 top-1 把 Linux 行排在 Windows 查询之前（三组相同，属排序而非有效性）。
归档里 move 组最后两次检索的参考编号仍是旧实现的错误结果（迁居后仍指向巴黎），所以按字面核对
是 22/34 → 31/34，按含义是 20/34 → 33/34。06 的 `--diagnostic` 命令读不了这份归档（它要列表、
归档是带 `cases` 的对象），以上是按公共验证协议自行重放的结果。

逐字率 100%、字符区间准确率 100%、历史回看 1/1、完整证据组合 3/4（以 06 的 `report.md` 为准）。
