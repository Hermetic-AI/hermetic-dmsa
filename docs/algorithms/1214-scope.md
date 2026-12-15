# 1214 条件化局部更新（01 方向）· 算法设计与实现

状态：规则版已交付（无模型、默认开启于写入路径、不改变公共 Add/Search 请求与响应）。
本文档为 01 方向专属；共享论文映射段落在文末「论文映射（待 05 串行并入）」，
按多 Agent 协作约定由 05 串行核对后并入 `docs/paper-mapping.md`。

## 1. 问题与失效点

一次 Add 只应更改被明确覆盖的范围。旧实现在自然语言写入路径上有四个失效点
（以 `docs/note/1214创新方向/probes.json` 重放确认）：

1. **条件没提取**：`adapters/text.py` 的 FACT 正则把「工作日/周末」留在值里
   （`value="在工作日喝咖啡"`），没有独立的适用范围字段；
2. **错误替换**：`adapters/fact_supersede.py` 同键异值即撤销——「周末喝茶」
   会撤销「工作日喝咖啡」，终态与写入顺序相关；
3. **更正被去重丢弃**：「住宿上限改为600元」与 500 元句只差一个数值，
   词集 Jaccard 超阈值判 `redundant` 直接拒绝；该句也不匹配 FACT 正则，
   不进事实层；
4. **读路径没用新状态**：`fact_hits` 只按 `(valid_from, revision)` 取最新组。

## 2. 数据模型

### 2.1 适用范围 guard（`kernel/scope_guards.py`）

guard 是排序去重的 `(维度, 取值)` 元组，空元组表示无条件。首版维度：
`day_class`（workday/weekend）、`month`（01–12，支持中文数字月份）、
`exam_week`、`region`、`city`。集合关系只有保守档位：

| 档位 | 判定条件 |
|---|---|
| `disjoint` | 同维度不同取值（唯一可证相斥） |
| `equal` / `subset` / `superset` | 无条件范围兜底，或库内 belongs_to 声明显式提供包含链 |
| `overlap` | 维度不可比、互不包含或声明缺失——不自动当包含，保守并存 |

维度层级 `KEY_PARENTS = {city: region}` 只是语法结构，不含任何地名；
「北京 ⊆ 国内」必须由用户显式写入「北京属于国内」类 belongs_to 断言，
判定函数只消费声明结果。

### 2.2 断言（`adapters/claim_scope.py`）

```python
ScopedClaim(subject, relation, value, guard, valid_from, valid_to,
            modality, span_start, span_end, body, role, old_value, preserved)
```

- `modality ∈ {assert, replace, except, uncertain, retract}`，对应提案校验的
  ADD/REPLACE/EXCEPT/RETRACT/UNCERTAIN；
- `valid_from/valid_to` 有效日区间左闭右开（「到4月30日」含当天，右端点 +1 天）；
  支持中文日期（X月X日、X年起）与 ISO 日期；
- `span_start/span_end` 相对整条消息正文的字符区间，左闭右开，可回读原文；
- `old_value` 是「不再喝咖啡」点名的旧值，供覆盖决策确定性锁定目标；
- `preserved` 表示句中明示「照旧/不变」。

### 2.3 存储（`coding/scope_store.py` + `coding/scope_reconcile.py`）

| 表 | 键 | 内容 |
|---|---|---|
| `scope_claims` | `(user_id, claim_id)` | 断言全集：来源 mid、request_id、known_rev、主体/关系/值/guard JSON/有效期/语气/原文区间/role |
| `scope_overrides` | `(user_id, event_id)` | 只追加覆盖事件：revision、event_seq、op、old/new claim_id、reason |

`claim_id = sha1(scope|mid|span|subject|relation|value|guard|有效期)[:20]`——
按来源与区间等稳定生成，不用正文哈希充当身份。同内容重写（同主语/关系/值/
范围/有效期）幂等跳过；同 request_id 异载荷沿用既有幂等预检报错。两表均懒建表
（`ensure_scope_tables` 只读探测，不破坏外层事务），清理由 `delete_scope`
探测后按 scope 删除（避免在打开的事务里触发 executescript 隐式提交）。

## 3. 断言提取（`adapters/claim_sentences.py` + `adapters/claim_patterns.py`）

按句末标点拆句、句内按逗号/分号拆子句，子句间继承主语、关系、范围与有效期：

- **范围词**：工作日/平时 → `day_class=workday`；周末/周六/周日 → weekend；
  考试周 → `exam_week=1`；X月 → `month=NN`（已给出完整起止日期时不重复提取）；
  「X出差/X地区」→ `region=X`；「仅(限)X」→ `city=X`。取值全部来自输入文本，
  没有地名清单。
- **关系词**：上限/标准/报销 → `limit`；闭馆/营业到 → `closing`；
  喜欢/喝/用 → `preference`；住在/搬到 → `home`；属于/隶属 → `belongs_to`。
- **值**：金额（`500元`）、时间（`晚上八点`，中文数字归一）、名词短语（`咖啡`）。
- **更正语气**：改为/改成/改到/改喝/延到/不再 → replace；仅/限/例外/期间 →
  narrow；照旧/不变/其余 → preserve（只表达保留，不给断言贡献范围词）；
  可能/考虑/疑问 → uncertain；作废/废除 → retract；也喜欢 → 强制并存。
- **主语省略**：第一个关系/替换/否定词之前的部分，剥掉日期、范围词与值形态
  后剩余头部；剥空则留空，由写入侧继承。
- **关系省略但有更正气味**（如「图书馆…延到九点」）：保留关系为空的证据断言，
  由写入侧确定性继承。

`refine_fact_value` 把既有 FACT 正则值文本精炼成裸值 + guard
（「在工作日喝咖啡」→ `("咖啡", (("day_class","workday"),))`），让旧英文/中文
同键路径与断言层共享范围语义；无范围词时行为与旧实现兼容（英文回归不变）。

## 4. 主语/关系继承与覆盖决策

### 4.1 确定性继承（`scope_store.inherit_subject_relation`）

主语或关系省略时，只从写入之前的用户断言中找候选：

1. 否定点名的旧值优先锁定候选（`old_value` 精确匹配）；
2. 值形态匹配（amount/time/text，`value_shape`）；
3. guard 可证相斥的候选剔除；主语相容 = 相等、一方为空或一方为另一方的子串
   （「图书馆」⊂「原图书馆开放安排」）；
4. 候选主语/关系唯一才继承；不唯一继承失败 → 断言降级 `uncertain`
   （证据保留，不覆盖任何已确认的值）。

助手/工具角色的断言一律降级 uncertain，不能推翻用户明确陈述。

### 4.2 覆盖决策表（`scope_reconcile._decide_op`）

设旧断言适用集合 G、新条件 H，仅当 `G∩H` 非空且可确定时局部生效：

| 新断言 | 关系 | 决定 |
|---|---|---|
| uncertain / 助手转述 | 任意 | 不产生覆盖事件，只保留证据 |
| 有界时间窗（valid_to 非空） | 任意 | `EXCEPT(temporal_window_overlay)`：窗口是覆盖层，不整体替换长期事实，期满自动回落 |
| replace（改为/不再） | `equal`/`superset` | `REPLACE(explicit_replace)`；`preserved` 且真超集时降级 `EXCEPT(preserved_except)` |
| replace | `subset` | 拒绝整体替换，降级 `EXCEPT(narrow_except)`（范围更窄不许全改） |
| replace | `overlap` | `UNCERTAIN(partial_overlap_uncertain)`，保守并存 |
| except（仅/限） | `subset` | `EXCEPT(narrow_except)` |
| retract（作废） | 任意相交 | `RETRACT`，只作用到能确定的主语 |
| assert（无更正词） | `equal` | `REPLACE(equal_scope_latest)`（沿用既有「同键最新表述取代」，兼容英文回归） |
| assert | `superset`/`overlap`/`disjoint` | 并存（ADD），无事件 |

REPLACE 与 RETRACT 同步把 temporal_facts 中的同源事实行置 `revoked` 并沿
`fact_support` 支持边传播（复用既有机制，原文保留、带版本、可 re-promote），
使旧读路径的状态与断言层一致。EXCEPT 不改旧状态，残余范围由读取侧标注。

## 5. 读取接口（`kernel/scope_revision.py`，交给 05）

```python
visible_claims(db, scope, *, valid_at="", known_rev=None, subject="",
               relation="", context=()) -> list[ClaimView]
revision_changes(db, scope, *, since_revision=0, until_revision=None) -> list[dict]
```

- `ClaimView` 每条可追到 claim_id、mid、request_id、known_rev、原文区间、
  主体、关系、值、guard、有效区间、语气与 `restricted_by`（例外残余标注）；
- `known_rev` 是已知版本上限（覆盖事件只应用 `revision <= known_rev`），
  `valid_at` 是事实有效日，时间区间与字符区间均左闭右开；
- REPLACE/RETRACT：旧断言在新断言生效（`valid_from <= valid_at`）后隐藏，
  时间串行的旧断言在生效日前仍可见（历史不倒流）；
- EXCEPT：有效日落入例外窗口或查询语境完整落入例外范围（含 belongs_to
  消解）时旧断言隐藏；否则保留并标注 `except_by:<claim_id>`；
- 语境匹配只排除同维度异值的可证冲突；语境未给出的维度不参与排除，
  未证实包含关系的 city 语境保留候选并带条件标注（下游可展示条件）；
- belongs_to 声明默认不混入可见断言，显式 `relation="belongs_to"` 筛选可见；
- 不可见（被覆盖/撤回）、未知与已限制（例外残余）三者分开表达；
  `revision_changes` 按版本区间返回事件及双方断言摘要（只读）。

## 6. 去重前的更正保护（`adapters/claim_rescue.py`）

在写入门控判 `redundant` 之后、落盘之前：

1. `has_substantive_correction(content)`：句中写明改为/不再/作废等更正词或
   否定指向 → 判 `novel` 救回；疑问与不确定语气不算；
2. 金额差异：新消息与被判重的既有切片两边都含金额且数值集合不同
   （`amounts_differ`）→ 判 `novel` 救回——只差一个数值也可能是新规则。

不整体关闭相似去重；普通重复表述仍被拒绝。

## 7. 与原设计方案的差异

| 原方案 | 实际实现 | 原因 |
|---|---|---|
| guard 用「条件掩码」表示残余范围 | guard 用有限维度键值对 + 例外残余标注 | 首版支持的条件（日类/月份/地域/考试周）都是离散维度，键值对可判定、可审计；日期例外走左闭右开有效期窗口 |
| 模型提名 + 程序校验（EXCEPT 等 op 由模型输出） | 规则层直接产出等价档位 | 第一阶段无模型；提案校验器（影子实验）是第二阶段单独派发任务 |
| 演示地域包含「由输入显式提供归属」 | belongs_to 断言（「北京属于国内」）+ `KEY_PARENTS` 维度结构 | 一致；无地名硬编码 |
| 「未知集合关系不自动当成包含」 | `REL_OVERLAP` 保守并存；语境匹配只排除可证冲突 | 一致 |

## 8. 验证

测试命令（项目根，PowerShell）：

```powershell
$py = ".\.venv\Scripts\python.exe"
$env:PYTHONPATH = (Resolve-Path .\src).Path
& $py -B -m pytest -q --no-cov -p no:cacheprovider `
  tests/test_scope_guards.py tests/test_claim_scope.py `
  tests/test_scope_store.py tests/test_scope_revision.py `
  tests/test_scope_metrics.py `
  tests/test_fact_supersede.py tests/test_fact_temporal_replay.py `
  tests/test_conditional_branch.py tests/test_track_views.py `
  tests/test_coding_http.py tests/test_coding_memory.py
```

结果：新增 55 个用例 + 定向回归全部通过；全量套件 2812+ 通过（另有 2 个与本
方向无关的失败：`tests/test_evidence_sets.py` 为 03 号 Agent 进行中的文件、
单独运行通过；`tests/test_independent_expand.py` 为环境性 git 挖样失败，
不 import 本方向任何模块）。改动文件 Ruff 全绿、严格 mypy 全绿。
05 号 Agent 的接线测试 `tests/test_scope_wiring*.py`（14 例）已在本副本通过，
联合检索路径的闸门/事实视图消费本方向断言的语义与现有实现兼容。

### 第一阶段必须对照：三方法指标（标注开发样例）

`tests/test_scope_metrics.py` 在同一组 8 个标注合成场景（S1–S8，含并存换序、
工作日改喝牛奶、金额修订、北京四月例外、可能改、去显式条件对照、考试周与
食堂无关主体隔离）上比较三种更新策略。**记账口径**：误覆盖只算「有表达却被
整体替换/撤回」的保留题；无表达（事实层根本收不下该句）单独计数；应改未改对
把无表达也计入——改不动就是没改对。

| 方法 | 误覆盖 | 应改未改对 | 相邻分支成对全对 | 旧版本污染 | 无表达 |
|---|---|---|---|---|---|
| 旧实现（同键替换 + fact_hits） | 2/13 | 4/4 = 100% | 0/4 | 0 | 11 |
| 按条件分键取最新（同一提取） | 0/13 | 2/4 = 50% | 2/4 | 0 | 0 |
| **局部覆盖（本方向）** | **0/13** | **0/4 = 0%** | **4/4** | **0** | **0** |

取舍结论（对应开发手册「若分键取最新已经同样好，保留简单实现」）：分键取最新
在地域包含消解（S5）与例外遮蔽（S8 图书馆平时/考试周）上不达标——它既不能用
belongs_to 声明把「北京4月」消解进「国内」，也无法把例外范围从一般规则的现行
结论里遮蔽掉，因此**不保留简单实现，保留局部覆盖**。

边界声明（如实）：期望值全部是手填标签，本对照只证明「标注范围检查下更新逻辑
正确」；去掉标注后的自然语言验收（未见表达、跨措辞）需经 05 接线后的真实
Search 与 06 复测，标记为**自然语言层尚未完成验收**。样本量 13 个保留题、
4 个更正题属开发样例规模，不构成产品实测。

必须用例的前后对照：

| 用例 | 旧实现（基线） | 新实现 |
|---|---|---|
| 两条偏好交换写入顺序 | 同键异值互相撤销，后写者抹掉先写者（fact_hits 任一查询只返回后写者） | 两种顺序下 workday→咖啡、weekend→茶 |
| 工作日改喝牛奶 | 消息不匹配 FACT 正则，不进事实层，咖啡仍是现行结论 | workday→牛奶、weekend→茶、旧咖啡 revoked 且历史可回看 |
| 国内 500 + 仅北京 4 月 650 | 例外句不进事实层，无法表达例外 | 声明北京属于国内后 4月北京→650、异地与 5月北京→500、旧 500 带例外残余标注 |
| 只写「可能改成 650 元」 | （对照）会按同键替换覆盖 500 | 500 仍是现行结论，650 仅保留为 uncertain 证据 |

已知边界（如实记录）：`fact_hits` 的读路径 tie-break 未改（读路径共用状态
判断按分工归 05），因此 HTTP Search 在 05 接线前对「工作日/周末」类语境查询
仍可能返回同键的另一条断言——写入状态已正确（并存/撤销语义由本方向保证），
标记为**模块已验，联合检索待验**。真实模型效果、延迟与费用未测（第一阶段无
模型路径）。

## 9. 关闭与回退方式

- 全量回退：还原本次改动的文件即可（见交付清单）；新增表 `scope_claims` /
  `scope_overrides` 独立于既有表，留在库中不影响旧行为。
- 行为级回退：`scope_reconcile` 的覆盖事件只在新写入时产生；不接入
  `scope_revision.visible_claims` 的读路径行为与旧版完全一致
  （`fact_hits` 未改，temporal_facts 的 guard 列默认空串时 `reconcile_on_insert`
  语义与旧版逐字节一致）。
- 去重救援回退：`write_service.add` 中移除 `has_substantive_correction` /
  `amounts_differ` 两个救援谓词即恢复旧门控行为。

## 论文映射（待 05 串行并入 docs/paper-mapping.md）

- **条件化局部更新**（本方向）：一次写入只更改被明确覆盖的范围；
  guard 维度键值 + 左闭右开有效期窗口表达适用条件，覆盖决策表区分
  ADD/REPLACE/EXCEPT/RETRACT/UNCERTAIN 五档，带版本覆盖事件（scope_overrides）
  保证历史回看不倒流。对应 CAVE-Mem（arXiv:2610.00238）的免训练经验适用
  判断与 HabitusMem（arXiv:2611.25855）的偏好范围与变化研究。
- **同键撤销的范围感知扩展**：fact_supersede 的同键有效性替换增加范围相斥
  判定，沿用 TEPA（arXiv:2608.07429）的撤销-审计-复活语义。
- **更正保护**：相似去重的例外通道（实质性更正词 + 金额差异），对应
  STALE（arXiv:2605.06527）指出的隐式冲突丢失问题。

## 第一阶段的语言边界（06 复核补记，2026-12-15）

评测端用 `benchmarks/memory_api` 的单方向对照（只打开 `scope_revision`）
实测得到：**断言抽取第一阶段只覆盖中文句式**。

| 写入两句话 | `scope_claims` | `scope_overrides` | 旧断言是否被抑制 |
| --- | ---: | ---: | --- |
| 中文：「我喜欢在工作日喝咖啡。」+「工作日改喝牛奶，不再喝咖啡，周末不变。」 | 2 | 1 | **是**（只开 `scope_revision` 即生效） |
| 英文：「On weekdays I drink coffee.」+「I drink milk on weekdays now, no more coffee; …」 | 0 | 0 | 否（旧断言照样交付） |

英文那两句没有被抽成断言（`temporal_facts` 也是 0），读路径因此没有可隐藏的行；
这不是接线缺失——中文句式下本模块的抑制行为是成立的。

**据此收窄第一阶段验收口径**：

- 断言抽取与条件化覆盖的验收**以中文句式为准**；
- 英文侧第一阶段只支持两类句式：**有效期区间**（`from X until Y`）与
  **显式撤回**（`was cancelled` 一类），这两类由事实层的有效期与撤回语义
  承担，不依赖断言层；
- 英文断言句式（如英文的「偏好 + 更正」）**不计入本方向第一阶段验收**，
  列为后续项：由本方向在 `claim_patterns` / `claim_scope` 里补齐英文模式，
  补完后重跑 `python -m benchmarks.memory_api.replay --arm only_01` 与
  `--arm ablation_01` 复核即可（评测框架不需要改动）。

评测证据与最小复现见 `benchmarks/results/memory-api-eval-1214/defects.md` 的 D7。

### 补记：英文断言文法已接上（2026-12-15，05 代为接线）

上面列的后续项已做。`claim_sentences.parse_claims` 的签名不变，内部按行路由：纯英文的行
（含拉丁字母且无汉字）走英文词表，其余走中文词表。新增三个模块（`dmsa/memory/adapters/`）：

| 模块 | 职责 |
| --- | --- |
| `claim_english.py` | 与 `claim_patterns` 同名的英文对应物：关系词、更正 / 收窄 / 保留 / 不确定 / 撤回语气、否定指向、条件维度（工作日 / 周末 / 考试周 / 地区 / 城市限定）、金额与时刻的规范化（写成 `500元` / `40美元` / `22:00`） |
| `claim_english_dates.py` | 起止日期：ISO 区间与单点、`from … to / until / through`、月名 + 日序（`May` 只在大写或介词后当月份）、`since …`、时刻；左闭右开，非法日期按「没写」处理 |
| `claim_english_sentences.py` | 句级解析 `parse_english_claims`：子句切分（年份、千分位、时刻里的标点不断句）、主语继承、否定挂接、问句与不确定语气降级；复用 `claim_sentences` 的 `_attach_negation` / `_mark_preserved` / `_pick_modality` |

查询语境（`kernel/support_revision.query_context`）同样按语言路由。主语、关系、取值都
casefold（与事实层同键），断言正文带句末标点（与事实行一致；中文断言不带）。

**与中文解析器的口径差异**（按英文句子结构定，没有强行对齐，01 可决定是否统一）：

1. 条件维度按维度覆盖：`I like coffee on weekdays but on weekends I drink tea.` 第二条只带
   周末；中文解析器对多子句是同维度累加；
2. 问句与不确定句整句降级、不造断言；
3. 代词 `I` / `we` 保留作主语（剥掉会让整句被当成没有主语而降级）；
4. 带日期窗口且被事实抽取器认领的句子（`Noah lives in Berlin from 2030-01-01`）不造断言，
   留给事实层——否则断言层会在写入时 REPLACE 并提前撤销旧值（`test_fact_freshness_bench`
   的读数曾因此掉到 0.8）。

**既有语义，未改**：`index_claims` 在写入时无条件执行（`scope_revision` 只管读取侧），所以
英文断言对所有配置都会写进 `scope_claims`；`_decide_op` 的「同范围不同值 → REPLACE」不看
新断言的 `valid_from`，写着未来日期的更正会提前撤销旧值（中文同样如此）。**中文解析器的
三处既有怪癖也未改**（留给 01）：问句检测失效（「？」切分时被去掉）；多子句的条件维度同维度
累加；范围词不在句首时丢地区（「2025年4月国内出差…」）。

**效果**（06 回放器，同一棵工作树上的开关对照）：五个开关全关时逐点相同（14/24 · 35/52）；
只开 05 时 41 → 45/52；01+05 时 18 → 23/24、41 → 52/52；全开 18 → 23/24、42 → 52/52。
旧确认集 6/8 与续期确认集 2/2 不变。

**旧测试的三处更新**（它们把「英文不解析」写进了断言）：`test_claim_scope.py` 的
`test_month_boundary_and_english_lines`（`Alice moved to Berlin.` 现在产出一条 `home` 断言）、
`test_scope_wiring.py` 的英文问句语境与英文搬迁两处。新增测试：`test_claim_english.py`
（文法，21 项）与 `test_claim_english_wiring.py`（按行路由、查询语境与端到端，5 项）。

## 10. 影子实验（第二阶段，固定提案，默认关闭）

按共用模型实验协议实现：提案只提名，程序决定可用性；影子结果只进影子记录，
不写正式覆盖事件；默认关闭。

### 校验器（`adapters/scope_proposal.py`）

```python
validate_pair(db, scope, pair: MessagePair, proposal: Proposal) -> Verdict
```

- `MessagePair` 只含候选编号与已授权旧句/新句及测试控制的版本坐标；
  `Proposal` 只有 `op/old_id/evidence_ids` 三个字段，多余字段由调用方拒绝；
- 判定顺序：`submitted_revision != current_revision` 的迟到回包先 **discard**
  （不得污染新版本）→ op 白名单（ADD/REPLACE/EXCEPT/RETRACT/UNCERTAIN）与
  编号越界检查 → **独立规则档位**（旧句新句重新走 01 条件文法，不采信提案
  词面）→ 提案与规则档位一致才 **shadow_only**，不一致按原因 **reject**；
- 主体不一致（食堂 vs 图书馆、常设展 vs 特展）、提问/可能（疑问未确认）、
  范围未知、范围比旧规则窄：一律不得整体替换；不同对象由正常写入路径独立
  处理，坏对不构成任何合法的旧→新关系（含 ADD 一并拒绝）；
- 相似句只差一个金额的同范围新表述按规则是替换，提案会被确认——更正不因
  相似而被拒。

### 影子回放（`adapters/scope_shadow.py` + 写入档位 2 钩子）

- 开关契约：`DMSA_FEATURE_SCOPE_REVISION` 环境变量（或显式
  `SearchPolicy(scope_revision=2)`）→ 档位 0 关闭 / 1 规则读路径 / 2 规则
  读路径 + 影子回放；档位 2 且注册了固定提案供给器
  （`register_proposal_provider`，内部配置，不改公共配置、不建模型客户端）
  时，`WriteService.add` 在**事务提交后**回放，失败只计数不影响正式写入；
- 四项检查（影子不写库，读的是正式路径已按规则落好的状态）：例外范围内新值
  生效、旧值隐藏或带例外残余标注；平时（反转维度后的语境）保留旧值；无关
  主体断言不受影响；新写入之前的版本回看仍是旧值；
- 影子记录落在独立 `scope_shadow` 表（同对同版本幂等覆盖），`shadow_records`
  是交给 05 的拟变更与拒绝原因只读入口；关闭（档位 0/1 或未注册供给器）时
  零调用、零记录，正式证据与关闭状态逐字节一致（测试锁定）。

### 规则 vs 提案对照（标注开发样例）

对每个标注对尝试全部五类提名：影子接受集合与规则档位**完全一致、零漂移**
（6 对 × 5 提名：正确提名 6/6 确认，30-6=24 个不一致提名全部按原因拒绝）；
误覆盖、应改未改对、相邻分支误伤均为 0；固定提案的调用与等待记账为 0。

### 真实模型效果 / 延迟 / 费用：未测，接入点如下

本轮未指定真实模型，按协议不创建模型客户端、不访问推理端点。真实推理的
唯一接入点是 `scope_shadow.register_proposal_provider`：把固定提案供给器换成
调用指定模型的适配器（由 05 的上层工厂注入，memory 层不 import 供应商 SDK），
`Verdict.call_ms` 字段已预留延迟记账，费用按协议在评测端折算。未测项如实
记录：真实模型效果、延迟分布、触发率与每净纠错成本均为未测。
