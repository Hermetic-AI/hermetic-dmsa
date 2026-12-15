# 06 反事实评测 · 交给其他方向的缺陷与待办

本文件由方向 06 的评测框架产出, 只记录**可复现的业务缺陷**与**评测侧的
未测项**, 不修改任何产品代码。复现命令见每条。

评测端只走 `POST /add` 与 `POST /search`, 所以下面每条都能用公开接口复现。

---

## D1 · 写入路径在「还没有任何写入」的库上删作用域会失败（回归, 已修复）

**归属**　方向 01 的写入路径改动（`scope_store.py` + `storage_write.py::delete_scope`）。

**最小复现**

~~~python
from dmsa.memory import CodingMemory
mem = CodingMemory(":memory:")     # 或一个全新 sqlite 路径
mem.delete_scope("u")               # 期望: 正常返回（删空作用域是幂等操作）
~~~

**当时的实际输出**

```
CodingMemoryError: coding memory database operation failed
  cause: sqlite3.OperationalError: no such table: scope_claims
~~~

**根因**　全新库里 `scope_claims` / `scope_overrides` 尚未创建（它们在第一次
写入时才被 `scope_store` 建出来）。`delete_scope` 却无条件对这两张表执行
`DELETE`, 于是空库删作用域必然抛错。正确做法是删表前先判断表是否存在, 或把
这两张表纳入统一的建表/迁移注册。

**状态**　**已修复**（2026-12-15 复核时全量回归已恢复全绿）。

---

## D2 · 五个方向的分项开关: 05 已生效, 其余四个在本批题上未触发

**归属**　方向 05（按 `prompts/README.md`, 05 独占共享装配与开关接线）。

**现状（2026-12-15 复核）**　产品的共享加载工厂
`dmsa.memory.kernel.features` 已交付, 五个开关挂在 `SearchPolicy` 上, 由
`DMSA_FEATURE_*` 环境变量读入。评测端不传策略, 只设环境变量, 并用
`/status` 的 `features` 字段核对产品实例里**实测到的档位**。

| 实验组 | 开关实测 | 成对全对率 | 改对 | 改错 | 新缺陷 | 响应变化 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `baseline` | 全 0 | 14/24 | — | — | — | — |
| `only_01` | scope_revision=1 | 14/24 | 0 | 0 | 0 | 0/52 |
| `only_02` | recheck=1 | 14/24 | 0 | 0 | 0 | 7/52 |
| `only_03` | evidence_sets=1 | 14/24 | 0 | 0 | 0 | 1/52 |
| `only_04` | source_span=1 | 14/24 | 0 | 0 | 0 | 2/52 |
| `only_05` | support_state=1 | **17/24** | **3** | 0 | 0 | 4/52 |
| `core_01_05` | scope_revision + support_state | 17/24 | 3 | 0 | 0 | 4/52 |
| `ablation_01`（关 01） | 其余四个 | 17/24 | 3 | 0 | 0 | 14/52 |
| `ablation_05`（关 05） | 其余四个 | 14/24 | 0 | 0 | 0 | 10/52 |
| `core_02` / `core_03` / `core_04` / `full` | 核心 + 对应可选模块 | 17/24 | 3 | 0 | 0 | 4–14/52 |

**结论**

* **05 的 `support_state` 生效且有正收益**: 过期或已失效的事实不再作为现行结论
  交付（变化点是 `cf-move-paraphrase`、`cf-state-dependent-chain`、
  `cf-state-validity-gate`）。改对 3、改错 0、新缺陷 0。**但不一致题对只有 3 个,
  样本不足, 差异不显著, 不得据此宣称收益。**
* **01 的读路径是接通的, 但英文题上测不出收益**: 中文句式下旧断言确实被抑制
  （见 D7 的对照表）; 英文句子不产生断言, 因此本批英文题上 0/52 变化。关掉它
  （`ablation_01`）分数不变, 但那是因为它在这些题上没起作用, 不是因为没接线。
* **02 会改变返回但不改变判定**: 7 个检索点的返回变了, 改对仍为 0。属
  「已触发、收益未测」。
* **03 只改变 1 个检索点的返回**, 判定不变。属「几乎未触发」（原因见 D9）。
* **04 对英文内容失效**, 已由 06 修复（D8）; 修复后 `only_04` 改变 2 个检索点,
  上下文长度从 371.0 降到 313.4 字符/次（省 15.5%）。

---

## D3 · 归档 probes.json 已过期

**现象**　重放归档 `probes.json` 的 7 组 / 34 次检索, 有 **9 处**与归档
`actual` 不一致:

* 事实视图不再保留句末标点（4 处, 如「我喜欢在工作日喝咖啡」→「我喜欢在工作日喝咖啡」）;
* `diag-update` 的四次检索开始返回更正消息「工作日改喝牛奶，不再喝咖啡，周末不变」,
  而不是旧的「我喜欢在周末喝茶。」。

**含义**　归档 `actual` 只能当参考, 不能当参考答案（本来就如此）。建议按新
实现重录一份归档, 否则每次复测都要解释这 9 处差异。

---

## D4 · 评测侧的未测项（不是产品缺陷）

| 未测项 | 原因 |
| --- | --- |
| 额外检索次数 / 内部补查次数 | 双接口不暴露检索计数, 只能用上下文长度与延迟做成本代理 |
| 额外模型调用成本 | 第一阶段不启用出题或判定模型 |
| 每个有效题的审核成本 | 第一阶段没有草案审核环节（模型出题是第二阶段任务） |
| 01 / 02 / 03 / 04 的收益 | 见 D2 与 D9: 已触发但未改变判定, 或根本没触发 |
| 未见确认集上的泛化 | 前 8 道确认题里没有「事实失效」这一类, 测不出 05 的收益; 补建的 2 道续期类题单列, 不与前 8 道混算 |

---

## D5 · 并行改动期间产品无法导入（瞬时, 评测端已能优雅降级）

**现象**　共享工作树上其他方向正在重构 05 的支持状态模块时,
`dmsa.memory.kernel.support_eval` 引用了 `dmsa.memory.kernel.support_store`
里尚未导出的 `ACTION_WITHDRAW`, 导致 **整个 `dmsa.memory` 包导入失败**,
全仓库测试同时变红。

**评测端的处理**　回放器在跑之前先检查产品能否导入:

* 导入失败 → 结果文件记 `status: environment_unavailable`, 附上完整导入错误,
  **不产出任何实验数字**, 退出码 0;
* 导入成功 → 正常回放, 并在报告里附上 `/status` 实测到的开关档位。

这条降级路径有回归测试守着（`test_product_import_guard_actually_imports` 防止
守卫被 lint 规则删成空实现, `test_unavailable_environment_produces_no_numbers`
守住「不产出数字」）。

**建议**　在共享工作树上做跨模块重构时, 先把新符号补齐再改引用方, 或让中间
状态可导入, 免得整棵树的测试同时变红。

---

## D6 · 续期类表述: 语义归属已确认, 缺的是查询期有效期过滤

**归属**　方向 05（失效传播与历史一致性）。

**语义归属（答复 05 的问题）**　续期类表述**属于产品语义**, 不是 05 的范围之外。
依据在 `dmsa/memory/adapters/fact_supersede.py` 的模块说明:

    键 = (subject, relation); 只有无界状态断言（valid_until 为空）参与撤销,
    有界时间窗是覆盖层, 不撤销长期事实;
    冲突 = 同键、不同 value; 新断言不带起始日期时撤销全部冲突旧断言,
    带起始日期时只撤销不早于它的旧断言, 时间串行的计划迁移由**查询期有效期
    排序**处理。

中文路径实测与该说明一致: 「我住在巴黎，有效期到 2024-12-31。」+
「我住在柏林，有效期到 2027-03-01。」→ 旧事实的 `fact_status` 写成
`revoked`, 闸门随即剔除。

**真正的缺陷**　上面说的最后半句「由查询期有效期排序处理」**没有实现**。

| 写入 | 查询 valid_at | 期望 | 实测 |
| --- | --- | --- | --- |
| 一般规则 500 +「For April 2025 … 650 yuan.」 | 2025-04-15 | 只交付 650 | 两条都交付 |
| 同上 | 2025-05-15 | 只交付 500（4 月已过期） | 两条都交付, 650 仍作现行结论 |

三种开关状态（全关 / `support_state=1` / `support_state=2`）的返回**完全一样**。

**最小复现**

~~~python
# 两句写入, 然后用 valid_at 查询
msgs = ["The domestic travel hotel limit is 500 yuan.",
        "For April 2025 the domestic travel hotel limit is 650 yuan."]
client.post("/search", json={"query": "What is the domestic travel hotel limit?",
                              "user_id": "u", "top_k": 5, "valid_at": "2025-05-15"})
# 期望: 只有 500; 实测: 500 与 650 都返回
~~~

**建议**　带起始日期的断言到期后由查询期按有效期过滤, 而不是靠撤销; 这条补齐
后, `cf-scope-exception-window`（例外到期后应恢复一般规则）才会通过。

---

## D7 · 英文内容不产生断言, 01 的条件化更新对英文无效

**归属**　方向 01（条件化局部更新）与事实抽取层（`claim_scope`）。

**现象**　同一组语义, 中文能抑制旧断言, 英文不能:

| 写入两句话 | temporal_facts | scope_claims | scope_overrides | 旧断言是否被抑制 |
| --- | ---: | ---: | ---: | --- |
| 中文:「我喜欢在工作日喝咖啡。」+「工作日改喝牛奶，不再喝咖啡，周末不变。」 | 3 | 2 | 1 | **是**（01 或 05 单独开都生效） |
| 英文:「On weekdays I drink coffee.」+「I drink milk on weekdays now, no more coffee; …」 | **0** | **0** | **0** | 否（旧咖啡照样交付） |

**根因**　英文这两句没有被抽成断言（`scope_claims` 为 0），因此 01 的读路径
（`scope_gate` → `claim_rules`）没有任何可隐藏的行; 05 的 claim 分支同理。
英文句式里 05 仍能生效的是另外两条路径: 带有效期区间的句子（`temporal_facts`
有 2 行, 闸门按有效期剔除）与显式撤回句（走 `fact_supersede` 的撤回语义,
不经 claim 层）。

**结论**　01 的读路径**是接通的**（中文表述可验证）; 问题是**抽取层的语言覆盖**,
不是接线缺失。

**决定（已收口）**　**收窄验收**: 第一阶段的断言抽取只覆盖中文句式, 英文仅支持
「有效期区间」与「显式撤回」两类句式; 英文断言题不计入 01 的第一阶段验收。
理由: 断言抽取是 01 的核心算法（`claim_patterns` / `claim_scope`）, 由 01 自行补
英文模式比在评测侧另写一套更可控; 而 05 的 `support_state` 与 01 的断言层共用
同一套语义, 补英文必须由 01 一次做完。

英文断言抽取列为 01 的**后续项**, 补完后重跑本框架的 `only_01` 与
`ablation_01` 即可复核（评测框架无需改动）。验收口径已同步写入
`docs/algorithms/1214-scope.md`。

---

## D8 · 英文长文本无法定位: 句末标点不含英文句号（已修复）

**归属**　方向 04（原始证据定位）的 `span_segments.py`。

**原现象**　`_TERMINATORS = "。！？!?；;"` —— **英文句号 `.` 不算句界**。

~~~python
from dmsa.memory.kernel.span_segments import segment_text
segment_text("The travel desk is open at 9. The limit is 500 yuan. Invoices are settled monthly. The code is issued by ops.")
# -> 1 句（应为 4 句）
segment_text("差旅台周一到周五办公。下午班次 18:00 结束。酒店预订需要项目代码。项目代码由运营团队签发。")
# -> 4 句（正常）
~~~

**后果**　`support_locate._anchor` 要求「至少两段」才给锚点, 英文长文本整段成
一句 → 锚点恒为空 → `locate_span` 不执行 → **04 的定位对英文内容完全失效**。
修复前 `only_04` 实验组 0/48 个检索点返回变化, 即便补了 1544 字符的长文本题
（超过 600 字符的触发阈值）仍然逐字不变。

**为什么自带测试没发现**　`tests/test_source_span.py` 的样例全是中文通知,
没有英文多句文本。

**修复（06 已按用户指示补上）**　新增 `src/dmsa/memory/kernel/span_boundaries.py`:
英文句号在「后面是空白或行尾、前面那个词不是常见缩写、也不是单字母」时算句界。
于是 `3.5`（小数）、`Mr.` / `e.g.` / `U.S.`（缩写）、`A.`（首字母）都不切,
`500.` 与 `at 9.` 照切。回归用例加在 `tests/test_source_span.py`
（英文多句切分、小数与缩写不切、英文长文本定位并逐字还原）。

**修复后的效果**　`only_04` 改变 2 个检索点（`cf-span-long-message`）, 上下文长度
从 371.0 降到 313.4 字符/次（**省 15.5%**）, 且原文可核验率 97/97、字符区间准确率
84/84 不变 —— 即定位收窄后区间仍逐字准确。

---

## D9 · 02 / 03 的触发条件（答复）与实测缺口

**归属**　方向 02（库内证据复查）与方向 03（完整证据组合）。

**02 的触发条件**（`support_policy_gate` → `recheck.plan_recheck`）:
只有当候选里存在**同键不同值、且写入顺序与语义顺序相反**的未消解信号, 并且
候选正文能推导出修订/引用键时, 才会真的补查一次; 否则按 `ordered` / `healthy`
停止, 不消耗额度。

**03 的触发条件**（`support_sets.select_order`）:
① 查询必须能切成多个必需子问题（英文实词/数字/中文词段各算一个）;
② 候选必须**装不下** `top_k` 或字符预算, 才会走「整组取舍」; 装得下时只做成套
交付、不改顺序; ③ 登记的支持组只在 `support_state` 打开时读取。

**实测缺口**

| 方向 | 补的题 | 结果 |
| --- | --- | --- |
| 02 | `cf-recheck-conflict`（同键新旧值并存） | **触发了**（返回变化 7/52）, 但旧值 500 仍作现行结论 → **补查没有解决旧值混入** |
| 03 | `cf-sets-crowded-budget`（多实词英文查询 + 候选超出 top_k） | **没有触发**: 该查询只召回 2–3 条候选, 远没到 top_k=3 的取舍线 → 03 无取舍可做 |

**结论与建议**

* 02 的补查路径是通的, 但它只把证据**拉回来**, 不把旧值**剔出去**; 旧值混入
  仍由 01 的断言层或 05 的闸门负责, 两者职责需要分清。
* 03 的收益依赖「候选池装不下 top_k」; 当前召回规模下（典型查询只召回 2–3 条）
  几乎不存在取舍, 所以它在本批题上无从发挥。要测出 03, 需要更接近真实规模的
  候选池（同一查询下召回 10 条以上且 top_k 更小）, 或让 05 登记支持组后由
  `registered_groups` 驱动成套交付。
* 评测端已按上述触发条件补题（`corpus_cases_triggers.py`）, 02/03 补齐后重跑
  `only_02` / `only_03` 即可复核。

---

## 复现命令

~~~powershell
$py = ".\.venv\Scripts\python.exe"; $env:PYTHONPATH = (Resolve-Path .\src).Path
& $py -B -m benchmarks.memory_api.replay --arm baseline --out-dir benchmarks\results\memory-api-eval-1214 --repeat 2
& $py -B -m benchmarks.memory_api.replay --arm only_02 --out-dir benchmarks\results\memory-api-eval-1214\arm-only_02 --compare benchmarks\results\memory-api-eval-1214\results.json
& $py -B -m benchmarks.memory_api.replay --arm only_03 --out-dir benchmarks\results\memory-api-eval-1214\arm-only_03 --compare benchmarks\results\memory-api-eval-1214\results.json
& $py -B -m benchmarks.memory_api.replay --arm ablation_05 --out-dir benchmarks\results\memory-api-eval-1214\arm-ablation_05 --compare benchmarks\results\memory-api-eval-1214\results.json
~~~
