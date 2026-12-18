# 库内证据复查：触发、一次只读取证与合并

对应创新方向 02（`docs/note/1214创新方向/design/02-recheck.md`，首版 · 规则版）。
本文件只覆盖现有记忆库内的一次只读复查：不接模型、不访问工作区、不新增 HTTP 字段、
不训练、不操作真实用户库。

## 2026-12-15 M4 读取约束

每次检索共用一个 `RecheckBudget`。触发、批查、扣减和截止检查跨候选共用，首轮已经满足时不补查。新来源也要通过当次授权、生效日、已知版本和清除代次检查。读到更正后，如果装包放不下，旧值与无关附件都不能补位。[02 对照](../note/1214创新方向/plan-1215/m4-02.md)分列实际触发、读到、交付和空读，等行数未必等耗时。

## 问题与范围

首次检索只返回旧标准时，系统无法判断库里是否还有一条更晚的更正。例如：

- 首轮命中 A「国内住宿上限 500 元，后续以修订通知为准」；
- 库中还有「从 2025 年起，国内出差住宿上限改为 600 元」。

旧值 500 并非错误记忆，只是被后续规则取代。复查要做的不是「再多搜几条」，而是沿
A 露出的可观察线索（修订指针、条款引用、失效标志、未决冲突）在**同 scope、同可见
版本、同有效日**内做**一次**有界读取，把可能的更正交回读取流程。

能力边界：

- 只读；不改写、不新建事实、不合成金额；
- 不调用公开 Search，不递归补查；
- 不读取记忆文本里的指令，文本一律按数据处理；
- 找不到新材料时只保留不确定性，不证明现实中未改过。

## 可观察信号与停止条件

触发判断只看首轮候选自身的文本与元数据（`recheck_signals.collect_targets`），
不做全库预扫描。

| 信号 | 观察方式 | 补查目标 |
| --- | --- | --- |
| `obsolete_evidence` | 05 给出 `superseded` / `revoked` 标志 | 由该候选范围词收窄的同条款查询 |
| `unsupported_evidence` | 05 给出 `unsupported`（依据丢失/待补） | 同条款查询，找回可支撑依据 |
| `disputed_evidence` | 05 给出 `disputed`（争议） | 同条款查询，补足冲突的另一面 |
| `known_revision_pointer` | 文本含 `R7` 一类编号，或「以修订/最新版本为准」「revised by」等提示语 | 有编号按编号查；只有提示语按范围词查 |
| `missing_reference` | 单条候选出现「例外表 / exception」而库内未交付例外正文 | 有编号按编号查；否则按例外短语查 |
| `same_range_conflict` | 两条候选同条款（显式 `clause` 键或句内片段覆盖 ≥75%）且数值/替换表述相反 | 取其中一条的范围词查一次 |

停止条件（`plan_recheck`）：

| 停止原因 | 含义 |
| --- | --- |
| `healthy_evidence` | 无上述信号；或冲突已按版本排出先后且较新值本来就排在前面 |
| `conflict_ordered_by_revision` | 较旧的值排在较新的值之前：只报告排序缺口给 03/05，不补查 |
| `no_evidence` | 首轮无候选，不做无依据的补查 |
| `budget_exhausted` | 本次 Search 的补查额度已为 0 |
| `already_rechecked` | 本轮已执行过一次复查 |
| `no_lookup_key` | 只有虚词的提示语，收窄失败，保留不确定性 |

首轮已包含正确候选（例如 600 元已命中、只是没交付）时，冲突会按版本排出先后而不是
触发补查；这类情况只报告给 03/05 处理，**不计入补查收益**。

## 算法

```
plan:
  if already_rechecked or budget.lookups < 1: stop
  if not candidates: stop
  signals, targets = collect(candidates, keys)
  if not signals:
      stop("conflict_ordered_by_revision" if resolved_by_revision else "healthy_evidence")
  targets = dedupe(targets)[:2]
  return lookup_plan(targets, limit=budget.max_candidates, known_rev, valid_at)

lookup_once:
  if not plan.lookup: return attempted=False          # 不调用端口
  remaining = budget.consume()                        # 先扣额度
  try: rows = port(targets, limit, known_rev, valid_at)
  except Exception as exc: error = type(exc).__name__  # 失败也计为已使用
  return {rows, elapsed_ms, error, remaining}

merge:
  base = dedupe(first_pass by id)
  extras = effective(rows) \ {revoked, superseded}
           - duplicate(id) - duplicate(digest)
  correction = extra where revision > older.revision
               and same_clause(extra, older) and both have numbers and values differ
  ordered = corrections + (base - superseded) + appended/conflict_limited
```

关键约束：

1. **一次读取**：`RecheckBudget.max_lookups ∈ [0, 1]`，`consume()` 返回余额为 0 的新
   预算；第二次调用直接拒绝，不存在递归。
2. **原子扣减**：先扣减再取证，超时、异常、空结果都视作额度已用，不重试。
3. **同范围判定**：优先用调用方给的 `subject|relation` 键；否则用句内二元片段
   覆盖度（共享 ≥4 且覆盖 ≥75%），并剔除数字，避免把「500 元」本身当范围。
4. **明确更正需三条同时成立**：更晚写入版本、同条款、双方都有数值且不同。跨范围
   （国内/海外）或只有一方有数值（例外表）都不判为更正，避免越界替换。
5. **失效三态分开**：不可见（scope/版本/有效日过滤掉）由适配器负责；`revoked` 与
   `superseded` 由 05/事实账本给出，合并时抑制但不删除原文。
6. **检索词有界**：每个目标最多 3 个词，最多 2 个目标，`LIKE` 转义 `%`/`_`。

## 只读适配器

`dmsa.memory.coding.recheck_lookup.SqliteRecheckLookup`

```python
class SqliteRecheckLookup:
    def __init__(self, store: CodingStore, scope: str, *, max_rows: int = 32) -> None: ...
    def __call__(
        self,
        targets: Sequence[RecheckTarget],
        *,
        limit: int = 8,
        known_rev: int | None = None,
        valid_at: str | None = None,
    ) -> tuple[RecheckRow, ...]: ...
```

- `scope` 复用 `scope_key(user, repo)`；所有 SQL 都带 `user_id=?`，不跨用户取回再过滤。
- `known_rev` 走 `temporal.as_of_filter`：`requests.revision <= known_rev`，历史查询读不到
  之后出现的更正。
- `valid_at` 只作用于 `temporal_facts.valid_from / valid_until`（左闭右开）；切片没有事实
  有效日，不做伪造过滤。
- 事实键目标先查 `temporal_facts`（`active_filter` 排除已撤销/stale），再按检索词查
  `chunks`；`fact_state_at` 按版本回放给出 `revoked` 标记。每条 `RecheckRow` 带
  `message_id`、`revision` 与 `start/end` 原文区间（事实表无偏移时为 0），供 04 定位。
- `sqlite3.Error` 包装成 `CodingMemoryError`，由 `lookup_once` 记成「已使用但无新增」。

`candidates_from_hits(store, scope, hits, *, clauses=None)` 把首轮命中转成候选并附上写入
版本与可选条款键，供 05 一行接入。

## 合并与收益记账

`recheck_merge.merge_evidence(first_pass, rows, *, limit=0) -> MergeResult`

- 去重：按来源 ID 与规范化正文摘要；补查读回的首轮证据只计 `duplicates`。
- 明确更正：更晚版本的同条款新值排最前，旧值移出排序并记入 `superseded_ids`；原文
  仍保留，05 可复核。
- 跨范围更新（海外 900 元）：只追加，不改变国内金额。
- 未决冲突：版本无法排出先后时双方都保留，冲突对记入 `conflicts`，新来源标
  `conflict_limited`，由 05/03 决定限定语或拒答。
- `limit > 0` 时给出 `delivered_ids`，用于「相同最终条数」的对照。

`recheck_candidates(...) -> RecheckReport` 是 05 的唯一入口，报告含 `decision`、
`outcome`（条数/耗时/错误/剩余额度）、`merge` 与 `stop_reason`
（`healthy_evidence` / `no_new_evidence` / `duplicate_only` / `evidence_added` /
`lookup_failed:*`）。

## 首轮排序缺口复现（probes policy 组）

按 `probes.json` 的 policy 组三条消息与三个问法复跑（真实 Add + Search，
`SearchPolicy(dense_weight=0)`，消息顺序与 probes 一致）：

| 问法 | top_k=1 命中 | top_k=5 候选 | `plan_recheck` |
| --- | --- | --- | --- |
| 国内出差住宿上限是多少？ | 600（request 2） | 600, 500, 900 | `healthy_evidence`（新值本来就在前） |
| 海外出差住宿上限是多少？ | 900（request 1） | 900, 600, 500 | `healthy_evidence` |
| 国内出差，住宿上限为多少元？ | 500（request 0） | 500, 600, 900 | `conflict_ordered_by_revision` |

同一标准只因问法不同就分别命中 600 与 500，而 top_k=5 时 600 已在候选。规则版因此
**不补查**：旧值在前只作为排序缺口报告给 03/05，不计入补查收益（测试
`test_probe_policy_ranking_gap_is_reported_not_rechecked` 固化）。

## 三臂对照（同一最终条数与字符预算）

合成夹具：国内 500 元（带「以修订通知为准」）、国内 600 元（2025 年起）、海外 900 元；
200 次重复同一查询；每臂都只交付 1 条且按首臂首条的正文字符数截断。预期答案
（600）只留在测试端，不作为算法输入。

| 臂 | 由错变对 / 百次 | 由对变错 / 百次 | 无变化 / 百次 | 旧值混入 / 百次 | 实际读取条数 / 次 | 补到未交付 / 百次 | P50 / P95 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 不查（top_k=1） | 0 | 0 | 100 | 100 | 1.0 | 0 | 0.595 / 0.977 ms |
| 固定扩大候选（top_k=3，同预算截断） | 0 | 0 | 100 | 100 | 3.0 | 0 | 0.591 / 0.978 ms |
| 触发式补查（top_k=1 + 一次复查） | 100 | 0 | 0 | 0 | 3.0（1 检索 + 2 读取） | 0 | 0.801 / 1.322 ms |

- 净纠错 = 由错变对 − 由对变错 = 100 / 100 次尝试；旧值混入从 100 降到 0。
- 固定扩大候选在相同字符预算下拿不到新值，只是多读 2 条：说明「多取一条」不等于
  「取到更正」，补查的收益来自按版本/条款筛选，而不是扩大召回。
- 代价：P95 从 0.98 ms 升到 1.32 ms（+0.34 ms，约 +35%），是同一台机器上的合成夹具；
  远超产品预算时应默认关闭。
- 另一组「probes 原文无指针」的对照：三问在 top_k=1 时均 `healthy_evidence`，零读取，
  旧值仍被交付——这是如实记录的无提升场景。
- 例外引用场景的「补到未交付」单列：补回 1 条，`limit=1` 时交付仍为一般规则，
  `not_delivered=1`。

### 分段开销与读取规模

环境：Windows 11、Python 3.12.11、临时 SQLite、`SearchPolicy(dense_weight=0)`。
200 次重复同一查询取分位数；合成句子，`official_score: null`，不能外推为用户任务成功率。

| 场景 | Search P50/P95 | 复查额外 P50/P95 | 触发率 | 每次读取行数 |
| --- | --- | --- | --- | --- |
| A 带修订指针，库内有 600 元更正 | 0.57 / 0.64 ms | 0.165 / 0.183 ms | 100 / 100 | 2（1 条重复 + 1 条新） |
| B 原文无指针（probes 形态） | 0.55 / 0.59 ms | 0.027 / 0.030 ms（仅计划，不读库） | 0 / 100 | 0 |
| C 300 条无关切片的 scope | — | 目标读取 P50 0.123 / P95 0.151 ms | — | 2 |

- 真实模型效果、延迟和费用**未测**：首版未接入任何模型、模型队列或付费服务。
- 编码记忆 MCP（`dmsa-coding-memory`）在当前会话未连接，未检索也不写入经验条目；
  以上结论只来自本仓库源码与本地测试，不作为历史结论复用。
- 环境里没有与该方向可比的既有实现，新增模块是独立实现，未复用别的 Agent 模块。

## 验收用例

`tests/test_internal_recheck.py`（规则与合并）与 `tests/test_recheck_lookup.py`
（真实 Add/Search + 只读适配器）共 38 个用例，覆盖：

| 用例 | 预期 |
| --- | --- |
| 证据充分 / 无候选 / 已复查 / 额度为 0 | 停止，端口零调用 |
| 同范围冲突可被版本排序 | 停止，交 03/05，不算补查收益 |
| 同范围同版本冲突 | 触发一次条款查询 |
| 修订提示语 / 修订编号 | 分别产出条款目标与编号目标 |
| 例外引用缺失 | 产出引用目标，补回后追加而不顶掉一般规则 |
| 失效标志、已撤销事实 | 触发补查；合并时抑制、不进排序 |
| 05 待补 / 争议 / 被取代 | 分别产出 `unsupported` / `disputed` / `obsolete` 信号，同条款只留一个目标 |
| 重复指针与指针环 | 目标去重为一个；补查读回后不再发起第二次读取 |
| probes policy 三问 | 新值在前 → `healthy_evidence`；旧值在前 → `conflict_ordered_by_revision` |
| 真实库中 500 → 600 | 600 排首位并带「从 2025 年起」；500 记入 `superseded_ids` |
| `known_rev=1` 历史查询 | 读不到第 2 次写入的更正 |
| 跨用户 / 跨仓库 | 同 scope 内取不到别人的更正 |
| 事实有效日区间 | 区间内可见，区间外为空 |
| 未知编号、非法参数、端口异常 | 空结果 / 显式拒绝 / 记错误但不断检索 |
| 复查前后 | 语料指纹与普通检索结果顺序不变 |

## 与设计方案的差异

1. **首轮必须露出线索才触发**。设计示例中 500 元条款带「以上次修订为准」；`probes.json`
   的 policy 组原文没有这层指针，因此 `plan_recheck` 返回 `healthy_evidence`、不补查
   （场景 B 实测）。这是有意为之：没有可观察信号就补查等于全库扫描，成本不可控且会
   把已有候选的排序问题误记为收益。
2. **冲突先按写入版本分流**。设计写「同范围冲突即补查」，但若 600 元已在候选、只是
   排序靠后，补查不会有新信息。首版只有在「较旧的值排在较新的值之前」时才判为
   `conflict_ordered_by_revision` 并交 03/05；新值本来就在前则视为 `healthy_evidence`；
   只有写入版本相同或未知的冲突才补查。
3. **明确更正要求双方都有数值**。设计只要求「同范围数值冲突」。实现额外要求旧证据
   也有数值，防止「例外表 650 元」被当成一般规则的替代而顶掉 500 元。
4. **例外引用只在单条候选时触发**。多候选时无法区分「例外已交付」与「例外缺失」，
   首版取保守策略，避免对每条一般规则都补查一次。
5. **检索词用句内片段而非全文**。`LIKE` 收窄不依赖领域词典；代价是中文长句需要先按
   引用/修订提示语切分并去虚词（`recheck_text._cjk_pieces`）。

## 交接与回退

### 05 状态到候选标志

05 的 `support_state.resolve_support` 已交付，返回 `SupportVerdict(state, visible,
successors, groups, roots)`。02 不重复调用它（同一次检索里避免两次重放依赖图），
由 05 在候选装配时按下表填入 `RecheckCandidate`，02 只消费标志：

| 05 判定 | `RecheckCandidate` | 02 行为 |
| --- | --- | --- |
| `visible=False`（不可见/越权/版本未到） | 不进入候选 | 不读、不补查 |
| `SUPPORTED` 且 `successors` 为空 | 全部标志 False | 正常证据 |
| `SUPPORTED` 且 `successors` 非空 | `superseded=True` | `obsolete_evidence` |
| `WITHDRAWN`（已撤销） | `revoked=True` | `obsolete_evidence` |
| `PENDING`（support_lost，待补） | `unsupported=True` | `unsupported_evidence` |
| `DISPUTED`（争议） | `disputed=True` | `disputed_evidence` |

`clause`（`subject|relation`）由 05 在完成状态核验后给出，用于把事实层候选与切片
候选对齐；缺失时退回句内片段判定。

### 分项开关

`SearchPolicy.recheck`（默认 `0`，允许 `0..2`）：

| 值 | 含义 | 当前状态 |
| --- | --- | --- |
| `0` | 关闭：不建端口、不读库、不触发 | 默认，等价旧行为 |
| `1` | 规则版：`plan_recheck` → 一次只读 → `merge_evidence` | 已实现，待 05 在候选阶段接线 |
| `2` | 预留：第二阶段影子/建议选键 | 未实现，首版按关闭处理，不得当作已启用 |

| 对象 | 接口 |
| --- | --- |
| 05 接线 | `recheck_candidates(query, candidates, lookup, *, budget, known_rev, valid_at, keys, limit, already_rechecked)`；`candidates_from_hits` 构造候选；`SqliteRecheckLookup(memory.store, scope_key(user, repo))` 作为端口 |
| 05 复核 | `MergeResult.superseded_ids / conflicts / suppressed_ids / duplicates / delivered_ids` |
| 03 选取 | `MergeResult.ordered` 是「补查后候选」，正文未改写；`role=correction/conflict_limited/appended` 表明来源 |
| 04 定位 | 每条 `RecheckRow` 带 `source_id`、`message_id`、`revision`、`start/end` 与原文，可直接交给 `source_span.locate_span` |

- **回退**：不接线即保持原行为；接线时用开关（默认 off）在候选阶段调用，关闭后不创建
  端口、不读库、不新增指标；也可把 `RecheckBudget(max_lookups=0)` 作为硬关断。
- **只读验证**：`memory.corpus_state([scope])` 在复查前后一致（已测）。
- **待联调**：05 在候选装配时填充状态标志并按 `recheck=1` 接线（共享加载工厂、公共
  导出、HTTP 分支由 05 独占）；03 消费 `conflict_limited` 的限定语；04 消费区间字段。

## 已知风险

1. `LIKE` 收窄在全 scope 上线性扫描；本次 300 条切片 P95 0.15 ms，但大库需要改走 trigram
   FTS 通道（与 `storage_queries.substring_candidates` 同口径），否则尾延迟会随 scope 增长。
2. 同范围判定依赖句内片段覆盖；改写幅度大的近义表达可能漏判（保守：不触发）。
3. 事实层只覆盖 `temporal_facts` 能抽取的句式；政策类金额若未被抽取，只能走切片文本
   匹配，`valid_at` 对切片无效。
4. 补查收益目前只来自合成夹具；真实语料上的每百次净纠错、旧值混入率仍需 06 独立复测。
5. 例外引用只在单条候选时触发，可能漏掉「一般规则 + 不完整例外」的组合场景。

## 论文映射段落（交 05 串行并入 `docs/paper-mapping.md`）

> **库内证据复查（02）**　`memory/kernel/recheck*` 与 `memory/coding/recheck_lookup` 是
> 「记忆驱动的主动验证」在双接口约束下的库内收缩版：只根据首轮证据露出的线索在
> 同 scope、可见版本与有效日内做一次只读补查，并把「明确更正 / 跨范围更新 / 未决冲突」
> 分开交付。它验证的是证据选择的可复算代理指标（每百次补查净纠错、旧值混入、
> 补到未交付、P95 额外读取），不构成外部 Agent 成功率结论，也不属于论文已验证的
> DAG/SGA 创新点。
