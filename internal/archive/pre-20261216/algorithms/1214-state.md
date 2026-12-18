# 1214 失效传播与历史一致性（05 方向）· 算法设计与实现

状态：规则版已交付，2026-12-15 复核后补齐三处缺口（来源根规则、必备用例的直接测试、读写开销指标）。默认全部关闭；五个方向各一个开关（`SearchPolicy` 字段，环境变量
`DMSA_FEATURE_<NAME>` 读取），05 同时负责公共读取路径的接线与最终集成。全部数字来自
本地临时库、合成语料与 06 的成对题回放，`official_score: null · 本地代理指标`。

## 2026-12-15 M4 联合读取

`ReadFrame` 为单次 Search 固定分区、有效日、已知版本与清除代次，按实际访问的 ID 分批核验权限。首轮、补查、邻片和补前提共用限制。撤销条款仅可用于关联当前状态 ID。末端重查完整组、预算和权限，随后核对代次。开库建表避免首次写入时隐式提交，消息与原件绑定在同一事务中回滚。详见[共享约定](../note/1214创新方向/plan-1215/m4-05-api.md)及[联合复验](../note/1214创新方向/plan-1215/m4-05-summary.md)。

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
（「工作日」）由 01 的 `extract_guards(query)` 取得，有效日的月份并入语境；英文查询走英文
词表（`adapters/claim_english.extract_guards`，`On weekends …` → `day_class=weekend`），
两个模块都延迟导入，缺失时语境为空。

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

子问题规格的第二条确定性来源是**领域词典**（`kernel/support_spec_lexicon.py`，05 代为接线）：
查询问到数额、期限或例外时（「上限是多少」/「limit」/「expire」），把答案成分补成子问题面
——候选正文里出现任一同义说法（`500 yuan`、`上限`、`does not apply`）才算覆盖。问数额或期限时
把「例外与限制」一并算作子问题。词典只收通用成分词，不含地名、表名与金额；只收不会被常见词
吃掉的说法（不收单独的「元」、`cap`、`fee`、`due`、`special`）。没有查询词能对上时（中文问英文
记）它是唯一的规格；有查询词时它把「同词却没数额」与「带数额」的句子分开。词典随 `evidence_sets`
生效，没有单独的开关；`query_specs(query, dictionary=False)` 或传入自己的词表即关闭或替换。
它在 06 的三套题上不改变成对指标（开发集 full 23/24 · 52/52、确认集 6/8、续期 2/2 前后一致），
收益在单元层面：只放得下一条时选出带数额的那条、只放得下两条时例外的数额排在一般规则之后。
模型提名规格是另一条路，按共用的模型实验协议另行联调，词典不替代它。

## 7. 持久化、重启与三实现互证

表（`kernel/support_schema.py`，随建库脚本创建，旧库打开时懒建）：`support_groups`、
`support_members`、`support_decisions`（只追加）、`support_status`（条款行与状态行）、
`support_provisions`（自述有效期）、`support_properties`（单值属性陈述，§17）、
`support_current`、`support_progress`、`support_edits`（依赖结构变更日志，触发器维护）、
`support_roots`（来源根反查表，同步时刷新）、`support_shadow`（05E 影子记录，§18）。

- **读取不依赖任何缓存**：每次从事件账本与依赖登记重放，所以多条读取路径、多个进程、重启
  前后对同一事实得到同一结论；显式引用按 scope 惰性物化（幂等、可重放），只读连接物化
  失败时退回「只用已物化的依赖」；
- **三实现互证**：读取重放（`load_graph` + `solve`）、独立全量重算（`whole_graph` +
  `forward_chain`，与前者不共用加载与推导代码）、增量累加器（`sync_support`）。
  `tests/test_support_propagation.py` 在多级链的每一步要求三者逐节点一致；
  `CodingMemory.verify_support_index(user_id)` 比对累加器与全量重算；
- **增量累加器**（`sync_support`，`kernel/support_propagate.py`）：不设写入钩子，种子来自各本账
  （`kernel/support_seeds.py`）——显式决定看 `support_decisions.revision`，事实看
  `temporal_facts.revision` 与 `fact_status_events.decided_revision`，原文行看新写入的状态行与
  属性陈述（同一主体 / 同一 (主体, 属性) 的行重判），切片信任以 `memory_stats.updated_at` 为水位，
  依赖结构看 `support_edits`（六只触发器在依赖组与成员表的增、改、删时记账）。从种子出发沿反查
  取下游闭包（前提方向查 `support_members` 的索引；来源根方向查按组维护的反查表
  `support_roots`，`kernel/support_reverse.py`），只在受影响集合内重算到不动点
  （`kernel/support_settle.py`，集合外的前提与来源根沿用已存结果，判定规则与读取路径、独立全量
  重算共用 `support_eval.derive`），只写变化的节点；状态与水位在同一事务内提交，中断后重跑得到
  同一结果。账本不足以判断时（整组被删而不知道少了哪些节点、没有水位、跨天、给了显式版本或
  `force=True`）退回整体重算，结果一致、只是省不下计算。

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
report = mem.sync_support("u")          # {rebuilt, seeds, touched, changed, fresh, gone, graph_nodes, overflow, elapsed_ms}
mem.sync_support("u", force=True)       # 不走账本, 直接整体重算 (结果一致)
check = mem.verify_support_index("u")   # {consistent, mismatched, missing, extra}
```

05E 影子实验没有门面方法，入口在内核模块（默认关闭，未注册供给器时是空操作；触发点没有接进
写入路径，§18）：

```python
from dmsa.memory.kernel.support_shadow import (
    clear_proposal_provider, make_task, register_proposal_provider, replay, shadow_records,
)

register_proposal_provider(adapter, model="qwen3:4b", prompt_version="shadow-prompt/1+…")
task = make_task("u", conclusion, premises, sources, script, revision, day)   # C / P1… / R1…
report = replay(mem.store, task, timeout_s=5.0)        # shadow_only / reject / discard / off
rows = shadow_records(mem.store.db, "u")               # 只读
clear_proposal_provider()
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
| | `support_sets.py` / `support_spec_lexicon.py` | 03 接线；子问题规格的领域词典（§6.4） |
| | `support_properties.py` / `support_property_grammar.py` / `support_property_rules.py` | 单值属性陈述的索引、识别与规则表（§17） |
| | `support_seeds.py` / `support_reverse.py` / `support_settle.py` | 账本驱动的变更检测、下游反查、受影响集合内的重推导（§7） |
| | `support_proposal.py` / `support_shadow.py` / `support_shadow_replay.py` | 05E：提案校验、影子回放与记录（§18） |
| | `support_progress_store.py` / `support_propagate.py` / `support_rebuild.py` / `support_verify.py` | 累加器、增量同步、独立重算、互证 |
| L1→L2 | `coding/support_api.py` | `CodingMemory` 上的五个公共方法 |
| L2 接线 | `coding/search_flow.py`、`coding/evidence_pack.py`、`kernel/views.py`、`coding/truncate.py` | 检索、装包、事实视图 |
| 清理 | `coding/storage_write.py` | `delete_scope` 主清单与懒建表探测组 |
| 对照工具 | `tools/support_policy_report.py` | 停用策略 / 传播成本 / 读写开销的可复算报告 |
| 影子实验工具 | `tools/support_shadow_cases.py` / `support_shadow_model.py` / `support_shadow_bench.py` / `support_shadow_report.py` | 合成任务与真值、本机模型适配器、运行器、报告（§18） |
| 未见集工具 | `tools/confirmation_set_gen.py` / `confirmation_set_families.py` / `confirmation_set_lexicon.py` | 可复现的确认集生成器（§19） |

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

**成本**（一次撤销后同步；触达数 = 进入重算的节点数；2026-12-15 空闲机器重跑）：

| 图 | 节点 | 撤销位置 → 触达 | 增量同步（含落盘） | 整体重算 + 落盘 | 增量 / 整体 |
|---|---:|---|---:|---:|---:|
| 局部 20×10 | 220 | 根 38 · 中 18 · 顶 1 | 6.37 · 5.13 · 3.54 ms | 9.71 · 9.94 · 9.62 ms | 0.66× · 0.52× · 0.37× |
| 交叉 20×10 | 220 | 根 220 · 中 51 · 顶 1 | 17.62 · 6.71 · 2.31 ms | 10.73 · 11.28 · 11.12 ms | 1.64× · 0.59× · 0.21× |
| 局部 40×20 | 840 | 根 78 · 中 38 · 顶 1 | 8.90 · 5.40 · 2.48 ms | 41.49 · 39.81 · 38.51 ms | 0.21× · 0.14× · 0.06× |
| 交叉 40×20 | 840 | 根 840 · 中 147 · 顶 1 | 62.93 · 14.01 · 2.90 ms | 42.84 · 42.70 · 42.41 ms | 1.47× · 0.33× · 0.07× |
| 局部 60×36 | 2220 | 根 142 · 中 70 · 顶 1 | 19.09 · 10.89 · 3.86 ms | 113.86 · 108.28 · 114.28 ms | 0.17× · 0.10× · 0.03× |

**结论（2026-12-15 修订）**：种子改为从账本取之后，一次同步的成本只与触达规模有关：
变更只波及图的一小部分时（中层、顶层、局部拓扑的根），`sync_support` 是单独跑一次整体
重算的 1.5–30 倍快，图越大差得越多。变更波及大半个图时（交叉拓扑的根：220 个或 840 个节点
全部触达），同步器自己就退回整体重算，这一行的「增量」实际是「变更检测 + 整体重算 + 来源根
反查表整表重建 + 入口的固定开销（引用行扫描、建表检查、事务）」，比单独调用 `rebuild_support`
慢 1.5–1.6 倍——两列量的不是同一件事，「整体重算」一列不含变更检测。择路阈值：
下游闭包超过 `MAX_AFFECTED = 4096`、或图超过 64 个节点且受影响的超过五分之一
（`WHOLE_ABOVE` / `WHOLE_SHARE`）时整体重算。上一版报告的「没有成本优势」是按节点逐个重算
自身判定找种子的结果，那部分固定开销与触达数无关；现在种子来自各本账的版本范围与水位（§7），
查询走索引。全部数字可用 `tools/support_policy_report.py`（`--quick` 只跑最小规模）逐行复算。
`sync_support` 仍是显式调用的可选能力，读取路径不读它：累加器的用途是审计视图
（`support_current` 一张表读完当前坐标）与互证。

**读写开销**（同一脚本，30 条短消息的语料；2026-12-15 重跑）：

| `support_state` | Add P50 / P95 | Search P50 / P95 | 写后首次检索 P50 / P95 | 首次检索结果 | support 表 | 库 |
|---|---:|---:|---:|---|---:|---:|
| 0 | 1.79 / 2.10 ms | 4.74 / 4.96 ms | 4.59 / 7.52 ms | 被取消的旧政策照旧交付 | 0 B | 688 KB |
| 1 | 1.66 / 2.06 ms | 5.77 / 6.37 ms | 10.84 / 16.71 ms | 旧政策不再交付 | 7.1 KB | 696 KB |

05 不在写入路径上做任何事，Add 延迟开关前后相当。**写后可见**是「下一次检索即可见」：取消
写入后的第一次检索就不再交付旧政策，代价是这一次检索多付惰性物化（因果引用、状态行与
属性陈述扫描）约 6 ms。额外存储是 support 各表的逻辑字节，全关时为 0。

读取路径开销（06 回放器经 HTTP，52 个检索点，2026-12-15 空闲时）：延迟中位数
baseline 3.4 ms → 只开 05 5.5 ms → 01+05 5.9 ms → 全开 6.4 ms。负载下测得的数字不可比
（上一轮 baseline 7.5 ms），以空闲时为准。单节点回放与它的上游闭包成正比（局部图 2.9 ms，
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
  `test_support_rules.py`、`test_validity_window.py`、`test_derived_support.py`、
  `test_support_properties.py`（单值属性取值更替，§17）、`test_support_ledger_sync.py`
  （账本驱动的增量同步，§7）；
- 05E 影子实验：`test_support_proposal.py`（固定夹具：时序、范围、并根、超时，18 项）、
  `test_support_shadow_cases.py`（合成任务的真值，4 项）；
- 代为接线的两处：`test_claim_english.py`（英文断言文法，26 项）、`test_support_spec_lexicon.py`
  （领域词典，8 项）与 `test_sets_wiring.py`（03 接线，7 项）；
- 未见集生成器：`test_confirmation_set_gen.py`（10 项）；
- 来源根与索引：`test_support_roots.py`（3 项）、`test_support_index_lag.py`（1 项）、
  `test_support_stop_policies.py`（停用策略对照的回归，2 项）；
- 接线：`test_scope_wiring.py` + `test_scope_wiring_rules.py`（01，14 项）、
  `test_recheck_wiring.py`（02，10 项）、`test_span_wiring.py`（04，7 项）、
  `test_sets_wiring.py`（03，7 项）、`test_feature_switches.py`（开关独立、默认关闭、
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
按作用域清理时一并删除（`support_schema.SUPPORT_SCOPE_TABLES`，13 张）：`support_groups`、
`support_members`、`support_decisions`、`support_current`、`support_progress`、`support_status`、
`support_provisions`、`support_properties`、`support_roots`、`support_shadow`、`support_edits`、
`fact_support`、`fact_status_events`；另有 `scope_claims`、`scope_overrides`、
`observation_status_events`、`rule_verification`（`storage_write.delete_scope`）。结构变更日志
`support_edits` 排在最后删——删依赖组时触发器还会往日志里记一笔。

### 12.1 部署差异清单（影子实验与本轮新增能力相对现有开关，只列不改）

现有开关原样保留，逐一核对它们与本轮新增能力的关系（2026-12-15 按代码核对）：

| 面 | 现状 | 与本轮新增的关系 |
|---|---|---|
| 分项开关 | `DMSA_FEATURE_{SCOPE_REVISION,SUPPORT_STATE,RECHECK,EVIDENCE_SETS,SOURCE_SPAN}`，默认全 0，只在 `CodingMemory` 没收到显式策略时读取（`engine.py`：`policy or load_policy()`） | 05 的闸门与核验随 `SUPPORT_STATE=1`。**05E 影子回放不由任何开关触发**：内核的 `replay` 只看进程内有没有注册供给器，不读档位；档位 2 是留给它的约定（评测工具给策略设的就是 2） |
| 入口（CLI） | `dmsa-memory-http`（`--profile` / `--storage` / `--candidate-chain` / `--api-key-env` / `--endpoint-env`）、`dmsa-coding-memory-mcp`、`dmsa-mcp-server`、`dmsa-console`、`dmsa-rsi-propose` 等，都没有档位或供给器的命令行参数 | **没有任何 CLI 入口会注册供给器，产品写入路径也不调用 05 的影子回放**。供给器只有 `tools/support_shadow_bench.py` 在自己的进程里注册（它直接构造 `CodingMemory(policy=SearchPolicy(support_state=2))` 并在每次写入后显式调用 `replay`），不经过任何服务入口。01 的影子钩子另算：`scope_revision >= 2` 时 `WriteService.add` 在提交后调用 01 的 `replay_after_commit` |
| 显式策略 | HTTP 入口在三种情况下把检索策略显式传给 `CodingMemory`：`DMSA_FROZEN_POLICY`（`deploy/compose.frozen-policy.yaml`）、`--candidate-chain`、`--profile competition`；其余情况（默认的 `sparse-dev`）传 `None` | 显式策略不受环境变量影响：**这三种情况下 `DMSA_FEATURE_*` 不起作用**，档位以那份策略里的为准（冻结文件没写就是 0）。只有默认档位下环境变量才生效。冻结策略与 `--candidate-chain` 互斥（原有行为） |
| Compose | `compose.yaml` 的 `environment:` 是显式白名单，没有任何 `DMSA_FEATURE_*`；`DMSA_PROFILE` 默认 `sparse-dev` | 容器内档位恒为 0；宿主机上设 `DMSA_FEATURE_*` 不会传进容器，要开需往服务的 `environment:` 里加。本清单不改 compose |
| RSI | `DMSA_RSI_ENABLED`（代码默认 true）、`DMSA_RSI_MODELS`（代码默认 false，compose 默认 true）、`DMSA_RSI_SERVICE_URL`、`DMSA_DECISION_*` / `DMSA_TEXT_*`（梯度层的模型端点） | 相互独立：影子供给器不读这些变量、不建它们那些客户端；RSI 不注册供给器、不读 support 表。影子实测（§18）用的是适配器自带的 Ollama 地址，与 `DMSA_DECISION_*` 无关 |
| 向量 / 嵌入 | `DMSA_EMBEDDING_BASE_URL` / `_API_KEY` / `_MODEL`、`DMSA_VECTOR_URL`（只在 competition 档） | 相互独立：影子与闸门不走向量通道；这些变量不触发任何模型派生投影 |
| 通用 MCP | `dmsa-mcp-server`（L4 通用记忆 MCP）不构造编码记忆、不读 `DMSA_FEATURE_*` | 不受影响。编码记忆 MCP 有两种连法：设了远端地址时走 HTTP（随服务进程的档位），否则在自己的进程里直接打开库（随自己进程的环境变量） |
| 控制台 | 不带策略构造 `CodingMemory`，评测经白名单子进程模板（`sys.executable -m benchmarks.*`）按实验组自行设环境变量 | 与服务进程同一套档位；控制台自身不注册供给器 |
| 无开关的两处（如实列出） | **英文断言文法**接在 01 的 `index_claims` 写入路径上，该路径无条件执行；**领域词典**随 `evidence_sets` 生效 | 英文断言对**所有配置**都会写入 `scope_claims`（中文断言本来就这样）。开关对照（06 回放器，52 个检索点）：五个开关全关时英文文法开与关逐点相同（14/24 · 35/52）；要回退只能回退代码，或按行路由处关掉（`claim_sentences.english`）。默认配置的检索结果不受影响，但库里的 `scope_claims` 会多出英文行 |

## 13. 给 06 的触发条件与复测命令

**各开关在黑盒 Add/Search 下何时介入**（06 的 D2 要求产品侧给出）：

| 开关 | 触发条件 | 本批开发题 |
|---|---|---|
| `support_state` | 候选里有：事实索引收录且过期/被取代/被撤销的事实；带显式因果引用的结论；条款行的主体被状态行取消；**自述有效期**的行（`is/was valid from … until …`、`valid until …`、`applies until …`、`is effective from … until …`、`takes effect from …`；`有效期自 … 至 …`、`有效期至 …`、`自 … 起至 … 止有效`） | 生效：改对 3 对 |
| `scope_revision` | 01 的断言文法登记过的行：中文（工作日/周末偏好、显式金额修订、带起止日的例外）与**英文**（2026-12-15 起英文行按同一流程走英文词表：偏好与更正、金额修订、带日期窗口的例外、条件维度） | 英文题现已触发：只开 05 时英文文法多对 4 个检索点，01+05 时 41→52/52 |
| `recheck` | 首轮候选露出「明确更正 / 跨范围更新 / 未决冲突」线索，且补查结果能通过闸门 | 首条有效 +1，成对不变 |
| `evidence_sets` | 候选条数 > `top_k`，或正文字符总数 > `max_chars`（默认 120000，黑盒下几乎不触发）；或有带完整依据的结论 | 首条有效 +1 |
| `source_span` | 单片长度 > 600 字符 | 成对不变 |

要补的题：03 把 `top_k` 压到 2–3 或写入长切片；04 写入 > 600 字符的通知；
05 的显式撤销与依赖登记没有黑盒接口，只能经因果引用行（独占一行 `This is because …`）构造。
旧确认集已被看过，新的未见集用生成器按种子出题（§19）。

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

1. **不设写入钩子**：失效检测来自账本（事件账本、依赖边版本、状态行版本、结构变更日志），
   任何写入路径（含别的进程、直接改库）之后下一次读取都能追上。代价是累加器要靠账本找
   种子，大半个图被波及时退回整体重算（§10）；
2. **累加器只覆盖正式登记图**：合并/迁移的账本隐式组只在读取路径解析；累加器与全量重算
   不含它们；
3. **读取路径不消费累加器**：回放保证多路径、多进程、重启一致，也保证 `valid_at` /
   `known_rev` / 查询语境任意组合下结果正确；
4. **显式决定占用新版本号**（口径与 Add 相同），而不是挂在写入事件上；
5. **交付方式是收窄与就地占位**，不删除原话也不在正文区插标注——来源头 `chars=S:E` 必须精确
   指向交付的正文；
6. **01 按不带日期调用**，日期逻辑前向补齐；查询月份并入语境；
7. **03 只在装不下时采用方案**；子问题规格由查询词加领域词典的答案成分派生；渲染格式不替换；
8. **04 只认 `ok`**，单片预算 600；
9. **自述有效期只认明确谓词**：`runs / lasts until` 兼有「生效至」与「举行」两种读法，
   一律不认，避免把带区间的过去事件当成过期规则；
10. **同源只认登记时的声明**（`root`），不从文字相似推断；没有声明的两行按各自的来源处理；
11. **清理注册补了十张表**（§12）。

## 15. 待联调、风险与建议（2026-12-15 修订）

- **抽取覆盖度**：主语相同的单值属性取值更替（`is named` / `expires in` / 改价 / 改期）已由
  属性层接住（§17），未见确认集 4/8 → 6/8。仍碰不到的是带窗口的状态陈述
  （`costs 20 per month from … until …`）与谓语不在四类单值属性里的句子（爱好、并列的偏好）；
- **中文的几种更正写法属性层不认**（冒烟集上发现，未改，留给 01 决定）：
  「我的狗现在改名叫球球了。」里更新位 `_ZH_UPDATE` 只收一个词，「现在改」连写时主语被吞成
  「我的狗现在改名」，与旧句「我的狗叫多多。」不同键，句末的「了」也留在取值里；
  「我的护照换发了，现在2032年到期。」带逗号分成两句，而到期规则要求主语与时间连写；
  「现在2032年到期」这种写法到期规则没有更新位，主语被吞成「我的护照现在」。三种写法下旧值
  都仍作现状交付。没有顺手改的原因：冒烟集与交接种子共用同一套题面模板，按它调规则等于把
  交接种子的「改名」「换发」两个题型变成已见；
- **01 的 reconcile 不看新断言的生效日**：同范围不同值一律立即 REPLACE 并撤销旧事实，
  写着未来日期的更正会提前让旧值消失（中文同样如此，属 01 既有语义，未改）；
- **英文文法与中文的三处口径差异**（按句子结构定，未强行对齐）：条件维度按维度覆盖
  （「工作日喝咖啡，但周末喝茶」第二条只带周末），中文解析器是多子句累加；英文问句整句降级
  不造断言；带日期窗口且被事实抽取器认领的句子（`Noah lives in Berlin from 2030-01-01`）
  不造断言，留给事实层，免得写入时提前撤销旧值。中文解析器另有三处既有怪癖未改（问句
  检测失效、多子句的条件维度同维度累加、范围词不在句首时丢地区），见
  `docs/algorithms/1214-scope.md` 补记；
- **英文断言没有开关**（§12.1）：写入路径无条件执行，全关时检索结果逐点不变，但库里会多出
  英文的 `scope_claims` 行；
- **03 的完整子问题规格**有了确定性的一条路（领域词典，§6.4）；模型提名规格按共用协议另行
  联调；
- **累加器**在小范围变更时有成本优势、大范围时退回整体重算（§10），读取路径不消费它；
- **影子实验**（§18）：内核（校验、临时副本回放、对照、打分、记录）已验证，但**触发点没有接进
  写入路径**——任务由评测工具显式构造，产品内没有选题逻辑，内核也不读档位；校验器「两个支持组
  并根后相同即拒绝」对 8B 模型是硬约束——它老实地把转述与原件并根后又把转述单列一组，被整体
  拒绝（19/42）；这是校验器的设计信号，没有为它放宽规则。真实模型只在本地 Ollama 上测过两个
  尺寸，14B/32B 显存放不下未测；
- 02/03 开启时补查净增证据率略降（0.20 → 0.14–0.17）；02 的 P95 尾延迟在小样本上不稳定，
  需在真实语料上复测；
- **未见确认集已被看过**：为汇报失败原因读了明细；旧确认集 8 题在生成器的 manifest 里标注为
  已见，新的未见集用种子出题（§19）。交接种子 `20261215` 只生成并核对过格式，没有评测、
  没有逐条看；冒烟种子 `7` 看过，不能再当未见集；
- `cf-sets-crowded-budget` 是开发集里唯一未过的题：两侧的 gold 都要求 `650` 与 `500` 同时
  交付，系统两侧也都交付了（逐点通过），但题目把关系标成 `change`（只改 `top_k` 3→6），
  「应改变而两侧结论相同」判失败——gold 自相矛盾，属 06 的 gold，未改；
- `cf-confirm-two-hobbies`（问跑步时间把下棋日期一起返回）是选取/判分口径问题，不属于
  有效性，未处理；冒烟集上的中文「同义改写」有零字面重叠的问法（「我怎么去上班？」对
  「坐地铁通勤」），词法检索召回为空，是真实的能力边界，未处理；
- 01 的影子表 `scope_shadow` 不在任何按作用域清理的清单里（05 的 `support_shadow` 在），
  留给 01 补登记；
- 编码记忆流程（AGENTS.md）：这个 MCP 工具在本会话里没有注册，沿用经 stdio 协议调用本项目
  `dmsa-coding-memory` 的办法。**开工前的检索没有做**，收尾时补做（四个检索点：一个命中了
  上一轮自己写的经验并据此更正，三个没有可用来源，反馈如实提交）；验证后写入 5 条（含两条
  更正），确认可检回，反馈只标了确认相关的来源 ID；
- 旧确认集的两道未过题都不在 05：`cf-confirm-dentist-date` 系统只交付了新值（19th），判
  「旧值被当作现行结论: 12」是因为 gold 的禁止值是裸数字 `12`，恰好撞上来源头里消息哈希的
  一段（`…b9c05512aeeda…`），是 06 的 gold 的假阳性；`cf-confirm-two-hobbies` 是判分口径。

## 16. 验证结果（2026-12-15）

| 检查 | 结果 |
|---|---|
| 全量 `pytest tests -q -p no:cacheprovider`（含覆盖率门禁 80%） | **3148 passed**，0 failed，覆盖率 90.44%，退出码 0 |
| `ruff check src/dmsa tests tools` | All checks passed |
| `mypy src/dmsa/memory` | no issues found in 181 source files |
| `mypy --explicit-package-bases tools/…`（本轮用到的 8 个工具脚本） | no issues found in 8 source files |
| 源文件行数 | `src/dmsa` 与 `tools` 下没有文件超过 300 行；本轮的测试文件也都在 300 行内（`test_claim_english.py` 274 行，按行路由、查询语境与端到端在 `test_claim_english_wiring.py`） |

三个阶段分开说：

1. **模块测试通过**：上表。本轮新增或改动的测试：`test_support_properties.py` 53 项、
   `test_support_ledger_sync.py` 11 项、`test_support_proposal.py` 18 项、
   `test_support_shadow_cases.py` 4 项、`test_claim_english.py` + `test_claim_english_wiring.py`
   26 项、`test_support_spec_lexicon.py` 8 项、`test_sets_wiring.py` 7 项、
   `test_confirmation_set_gen.py` 10 项；
2. **公共接口接通**：06 回放器的各实验组都能经 `POST /add` / `POST /search` 跑通，本轮的回放
   没有接口失败；`/status` 报出各开关的实测档位；没有新增 HTTP 参数、MCP 工具或评分口径；
3. **联合评测**（06 回放器经 HTTP；本地代理指标，小样本，不做显著性结论）。下表是同一棵
   工作树、同一天的结果（英文文法开）：

| 套件 | 基线 | 只开 05 | 01+05 | 全开 |
|---|---|---|---|---|
| 开发集 24 题 / 52 检索点 | 14/24 · 35/52 · 旧值 9 | 18/24 · 45/52 · 旧值 1 | 23/24 · 52/52 · 旧值 0 | 23/24 · 52/52 · 首条 47/52 |
| 旧确认集 8 题 / 18 点（已见） | 4/8 · 11/18 · 旧值 3 | 6/8 · 13/18 · 旧值 1 | 6/8 · 13/18 | 6/8 · 13/18 · 首条 17/18 |
| 续期确认集 2 题 / 4 点 | 0/2 · 旧值 4/4 | 2/2 · 4/4 | 2/2 · 4/4 | 2/2 · 4/4 |
| 未见集冒烟（生成器，种子 7，32 题 / 72 点，已见） | — | — | — | 23/32 · 56/72 · 首条 62/72 |

**英文文法的开关对照**（把英文行的断言解析与英文查询语境在本进程内关掉，其余不变）：

| 实验组 | 英文文法关 | 英文文法开 |
|---|---|---|
| 基线（五开关全关） | 14/24 · 35/52 · 旧值 9 | 14/24 · 35/52 · 旧值 9（逐点相同） |
| 只开 05 | 18/24 · 41/52 · 旧值 2 | 18/24 · 45/52 · 旧值 1 |
| 01+05 | 18/24 · 41/52 · 旧值 2 | 23/24 · 52/52 · 旧值 0 |
| 全开 | 18/24 · 42/52 · 首条 43 | 23/24 · 52/52 · 首条 47 |

默认配置的检索结果不受英文文法影响（§12.1 列了它无开关这一事实）。未过的题与归因：
`cf-sets-crowded-budget`（gold 自相矛盾）、`cf-confirm-dentist-date`（gold 的裸数字撞哈希）、
`cf-confirm-two-hobbies`（判分口径）。冒烟集未过 9 题：改序 3（英文两题把另一条爱好的日期
一起返回，按 06 的口径算跨作用域污染；中文一题两字查询空返回）、改名 2 与换发 2（中文更正
写法属性层不认）、同义改写 2（中文零字面重叠的问法）。延迟中位数（空闲时）：baseline 3.4 ms →
只开 05 5.5 ms → 01+05 5.9 ms → 全开 6.4 ms；冒烟集全开 4.9 ms。

逐字率、字符区间准确率、历史回看与完整证据组合的数字以 06 的 `report.md` 为准；归档中文诊断
样例（`docs/note/1214创新方向/probes.json`，7 组 34 次检索）在英文路由开与关两次重放里逐检索
完全一致，按字面子串计数三组分别是 22/34、22/34、31/34（按含义核对是 20/34 → 33/34，两种口径
的差别在文档旧版里已有说明）。

## 17. 单值属性取值更替（2026-12-15）

事实索引只收几种固定句式，`My passport expires in 2035.` / `My dog is named Bella now.` /
`月费涨到 40 元` 这类**单值属性**陈述进不了 `temporal_facts`，原先事实、条款、状态、自述有效期
四条规则都碰不到——未见确认集上改名与换发两题因此未过。

- **文法**（`support_property_grammar.property_statement`）：四类天然单值的属性——名字、到期、
  时间、数额（含上限 / 预算这类额度）。主语 1–8 个词，首词不能是疑问、条件连词或代词
  （`If the pass expires …` 是假设）；取值必须像对应的类型（时间、数额或名字），免得把互不相干
  的陈述当成同一属性的两个取值；「喜欢 / 爱好」这类可以并列的偏好不收；主语与属性之间可带
  更新说法（`was renewed and (now)` / `现在` / `改`）。规则表与取值规范化在 `support_property_rules`
  （金额不分币种符号与千分位、时刻写成 24 小时、日期并成 ISO、大小写折叠），与事实层同键；
- **生效日**：句首的 `From 2025 …` / `自 2026 年 3 月起 …` 是取值的生效时间，在此之前的回看
  仍按当时的取值；写了生效时间却认不出是哪一天的不登记，免得提前取代旧取值；
- **索引**（`support_properties`）：陈述行在扫描显式引用的同一趟里按写入版本与生效日登记
  （只有证据状态层的读取、同步才触发扫描，重复扫描幂等）。`current_properties` 给出某
  (主体, 属性) 在该有效日、该版本下的全部现行取值；
- **判定**（`support_lines`）：有了这一整档，才能区分「取值被后来的陈述换掉」（旧句不作现状，
  原因码 `superseded`）与「同一版本里并列的不同取值」（争议）。随 `support_state` 生效，
  关掉开关后这些行不参与判定。

效果：旧确认集 4/8 → 6/8（改名、换发两题改对，只开 05 即生效）；开发集与续期确认集不变。
不认的写法见 §15（带窗口的状态陈述、中文的几种更正句式）。

## 18. 05E 影子实验：内核、固定夹具与真实模型实测

**边界**：模型只提名依赖组，程序决定可用性；通过的提案只在**临时副本**里生效，正式库不新增
依赖边，只多一行影子记录（`support_shadow` 表，随作用域清理删除）。**触发点没有接进写入路径**：
任务由调用方显式构造（`make_task`），目前只有评测工具在写入之后调用；产品内没有「哪条结论
值得问、给哪些候选前提」的选题逻辑，内核也不读 `support_state` 档位（档位 2 是留给它的约定）。
默认关闭：未注册供给器时没有客户端、没有任务、没有派生投影。

**校验**（`support_proposal.validate`，纯函数）：输入只有一个结论、若干候选前提与若干原件，
临时编号（`C` / `P1…` / `R1…`），编号到正式节点的映射留在程序里；输出只允许四个字段。按次序：
时序（`submitted_revision != current_revision` 的迟到回包丢弃）→ 编号越界 → 并根（声明了同根
的对并成一个根；两个支持组并根后相同、或只差一个前提而这两条文字相互包含，都不算两条独立
依据）→ 明确依赖（每个支持组要有自己的原件）。`valid` 只进影子记录，`invalid` 拒绝，`stale`
丢弃。固定夹具 18 项（`test_support_proposal.py`）逐条验证时序、范围、并根、超时、撤权与
作用域已清；合成任务的真值由句子结构给出、只在评测端（`test_support_shadow_cases.py` 4 项）。

**真实模型实测**（本机 Ollama 0.11.6，`http://127.0.0.1:11434`，零费用；用户明确指定前不装
权重、不调付费接口）。42 个合成任务 / 模型：六个题族（差旅、报销、权限、截止日、中文差旅、
中文报销）轮流出现，按任务序号的固定周期决定单组 / 双组、有无转述、有无噪音，干扰前提 0–2 条，
每五个任务有一个不受撤销影响的旁观任务；其中 6 个注入迟到回包、3 个注入超时探测；真值只在
评测端。
提示版本 `shadow-prompt/1+e8a9dbb193d1fd36`（哈希覆盖 system 与 user 两段），`temperature 0`、
`num_ctx 4096`、`seed 1214`、`think false`、`format json`。

| 指标（分子 / 分母） | qwen3:4b（Q4_K_M，`359d7dd4bcda…`） | qwen3:8b（Q4_K_M，`500a1f067a9f…`） |
|---|---|---|
| 合法（仅影子）/ 拒绝 / 丢弃 | 28 / 5 / 9（共 42；丢弃 = 6 迟到 + 3 超时） | 14 / 19 / 9 |
| 拒绝原因 | 并根后相同 2、缺自己的原件 1、转述冒充依据 1、多余字段 1 | 并根后相同 16、缺自己的原件 2、转述冒充依据 1 |
| 误停 + 漏停（应停 52 步）：基线 → 影子 | 0 + 31 → 5 + 10 | 0 + 31 → 3 + 20 |
| 净纠错（变好 / 变差） | +16（13 / 0） | +8（7 / 0） |
| 波及精确率 / 召回（对照 34 步 / 20 步） | 1.0 / 0.65 | 1.0 / 0.38 |
| 偏移（影子 vs 基线）/ 回看历史差异 / 正式表改动 | 0 / 0 / 0 | 0 / 0 / 0 |
| 触发率（决策行 → 调用） | 42/42 = 1.0 | 42/42 = 1.0 |
| 输入 / 输出 token | 21007 / 2643 | 21217 / 2287 |
| 热调用 P50 / P95 / 最大 | 0.77 s / 1.44 s / 2.84 s | 1.89 s / 3.39 s / 4.71 s |
| 落在默认 5 s 超时内的比例 | 100% | 100% |
| 冷启动重载 P50 / 最大（3 次） | 2.48 s / 2.51 s | 5.14 s / 7.21 s |
| 吞吐（token/s） | 86.3 | 32.1 |
| 模型墙钟合计 | 41.5 s | 95.9 s |
| 每净纠错成本 | 2.59 s · 1478 token · 0 元 | 12.0 s · 2938 token · 0 元 |
| 传输错误 | 0 | 0 |

读法与限制：两个模型都没有把任何一步变差（变差 0），误停来自把干扰前提当成缺一不可的成员；
**更大的 8B 反而更差**——它老实地把转述与原件并根之后，又把转述单列成一组，被校验器整体拒绝
（16/42），没有为它放宽规则。任务、提示与 06 的题库无关，这里的效果不能换算成 06 套件上的
收益；样本是合成的，不估计真实分布；14B / 32B 在 8 GB 显存上放不下，未测；除这两个尺寸外
没有测过任何模型。首次磁盘加载 16–18 s 只出现一次，不计入冷启动重载。

## 19. 未见集生成器（`tools/confirmation_set_gen.py`）

旧确认集已被看过。生成器按种子可复现地出一批与它同族、不同实体的新题（06 的题库格式），
标准答案在生成时与题目一起写好，真值只取决于句子结构，不跑系统、不接模型。

- 八个题型与旧确认集一一对应（同义问法 / 改一个日期 / 两条爱好换序 / 增一条失效来源 / 改名 /
  另一用户的同名信息 / 换发 / 同义改写），中英文各半，实体、星期、日期、编号由种子决定；
- 标准答案里的数字都带单位或日期后缀（`12日` / `12th of March` / `2035年`），编号用六位数字，
  避开旧确认集里出过的那种假阳性（裸数字撞来源头的哈希，§15）；
- 每次生成先做**静态自检**（每侧的必需依据在该侧来源里；禁止出现的值能在同一题某一侧的来源里
  找到；两侧题号一致），`--check` 再用 06 的加载器读一遍；manifest 把旧确认集的题号标注为已见；
- 用法：`python tools/confirmation_set_gen.py --seed <种子> --count 32 --out <目录> --check`，
  再把 `cases.jsonl` 与 `gold.jsonl` 交给 06 的评测入口（`--suite confirmation --cases … --gold …`）。

状态：冒烟种子 `7`（32 题）已评测、已逐条看过，**不能再当未见集**；交接种子 `20261215`
（32 题，中英文各半）只生成并核对过格式，**没有评测、没有逐条看**，文件在仓库外的
`%TEMP%\dmsa05\holdout-20261215\`，可随时用同一条命令重新生成。题型模板与冒烟集相同，所以它
检验的是「同一题型换实体」的泛化，不是新题型；冒烟集上暴露的中文缺口没有去修（§15），交接
集上对应的题型预期会同样未过。题目一旦被逐条看过或用来调过参，请换一个种子。

