# 待优化点与权限边界

这份文档汇总 hermetic-dmsa 截至 `0.2.0.dev0` 的全部待优化点、明确的能力边界与权限/鉴权事实。它只对当前代码和文档负责，不把"计划做"写成"已具备"，也不把合成自测写成官方成绩。所有判断都能回到代码位置或既有文档。

最后更新：2026-11-25 · 分支 `main`（由 `feat/coding-memory-rsi` 合并）

---

## 一、先说清楚它是什么

DMSA = **D**ifferentiated **M**emory **S**elf-evolving **A**gent，`hermetic` 指自包含、可离线。原始设计是"记忆可微"四件套（PMD 溯源梯度 → SGA 语义梯度聚合 → ToolBP 工具反向传播 → MCP 接入）。

但产品重心已经从"可微记忆 + 多 agent 共识"移到**编码记忆检索层 + 离线 RSI**。这是理解所有待优化点的前提：名字里的"Self-evolving"目前是叙事，不是完整能力；真正跑通的是内层 RSI 和检索侧的证据纪律。

它的差异化来自**任务收缩**——把"通用 agent 记忆"缩到"仓库内工程证据"——不是技术领先。把同一套东西搬到用户偏好记忆，没有标识符、没有测试可验、outcome 无从判定，立刻失效。

---

## 二、待优化点总表

状态说明：`待做` = 未实现；`已实现·默认关` = 代码在、开关默认 0；`需重验` = 行为变了但数字还没重跑；`设计取舍` = 明确判断不做。

| # | 待优化点 | 领域 | 状态 | 为什么重要 |
|---|---|---|---|---|
| 1 | 缺陷修复召回 51.52% | 检索质量 | 待做 | 比新功能 70.59% 低近 20 点，缺根因因果链 |
| 2 | 代码结构理解只有 5 类正则锚点 | 检索质量 | 待做 | 无调用图/数据流/跨文件依赖 |
| 3 | `relation_window` 默认 0 | 检索质量 | 已标注·默认关 | 已全面标注「需手动开启」并留配对回放存档（1208），默认值仍 0 |
| 4 | 稠密通道非 ANN | 规模 | 待做 | 默认 scope 内有界扫描（≤10,000 片），大规模未验证 |
| 5 | 交付预算与平台契约冲突 | 检索质量 | 已缓解 | 平台写死 `top_k=100`，曾压到 12 条导致交付量掉到 12% |
| 6 | 外层自进化只是"比较两个提案器" | 自进化 | 待做 | 默认不自动激活，无长期对照实验 |
| 7 | 门禁只认 recall/NDCG，lineage 被拒 | 自进化 | 已实现 | 门禁 v3 已纳入取代送达率/provenance 维度并重标定成本规则，见 4.2 更新 |
| 8 | PMD 双向 DAG 未接入产品 | 架构 | 部分实现 | `memory_lineage` 只记派生层边，不等于完整 DAG |
| 9 | 条件化冲突分支 | 检索质量 | 部分实现 | 12-08 确定性子集 + 12-12 离线隐式条件抽取（模型辅助、显式优先）；检索/装包尚未按分支展示 |
| 10 | SGA / ToolBP 在线接入 | 架构 | 设计取舍 | 破坏确定性 / 与 Add·Search 无自然接口 |
| 11 | 评测是最软的一环 | 评测 | 需重验 | 合成 selftest 15 任务 + AML 一次，非官方成绩 |
| 12 | AML 70.59% 未重跑 | 评测 | 需重验 | 新增通道默认关闭，旧数字只对旧策略成立 |
| 13 | 原文永不删导致库膨胀 | 工程 | 待做 | 302,143 切片 / 仅 153,234 条不同正文 |
| 14 | 跨仓库复用要显式 consolidate + transfer | 工程 | 设计取舍 | `scope=user#repo` 硬隔离，不串味但也不能自动泛化 |
| 15 | Hook 失败只记日志、退出码 0 | 工程 | 设计取舍 | 永不阻塞开发，代价是可能静默丢一轮 |
| 16 | 生产规模与服务商兼容性未验证 | 规模 | 待做 | 1.8B token 未压测 |

---

## 三、检索与排序质量

### 3.1 缺陷修复 51.52%：缺根因因果链

新功能 70.59%、缺陷修复 51.52%，20 点落差是这个系统的边界投影。"找相似功能"吃词面红利（标识符是强信号），"找根因"需要真正的因果链。

代码里有多跳骨架（`MAX_HOPS=3`），但扩展词只来自已命中证据的路径与符号，深度不够。要补的是"测试失败 → 栈帧 → 修改点 → 引入版本"这条链，而不是再加一路词面匹配。这一步无论如何绕不开对代码结构的理解（见 3.2）。

### 3.2 代码结构理解很浅

`code_anchors` 只有 `modifies / mentions / defines / test / frame` 五类正则，全部来自轨迹原文里的显式标记，不做语义推断。没有调用图、没有数据流、没有跨文件依赖。

对比 HippoRAG 的 PPR 图传播，这是另一个量级。`code_relations` 虽然把锚点转成了工程关系边（`defines_symbol / validates_test / touches_file`），但表达力受限于锚点本身。

### 3.3 `relation_window` 默认 0

`SearchPolicy.relation_window` 默认 `0`（定义见 `src/dmsa/memory/coding/models.py:107`，范围 `[0, 20]`），意味着"改了同一文件 / 定义了同一符号 / 被同一测试覆盖的历史切片"这种关系扩展，**默认配置下根本不生效**。文档里把它当卖点写，但默认值让它在开箱使用时缺席。

已按后一条路线处理（2026-12-08）：文档每个提及处标注"需手动开启"，并以
`benchmarks/coding/switch_replay.py` 的合成语料配对回放
（[switch-replay-1208.json](../benchmarks/results/switch-replay-1208.json)）逐开关存档
机制判别力——关系扩展在合成语料上 recall 0→1，但 token +63%、且语料是自建最小对照，
不足以支撑改默认值。默认值保持 `0`，等真实语料净增与预算合规（token ±5%）证据。

### 3.4 稠密通道不是 ANN 级

默认是 scope 内有界精确扫描（≤10,000 切片），Qdrant ANN 是可选路径。10,000 片之后行为没有验证过，1.8B token 规模未压测。这决定了它目前只能算单机/小团队工具——这一点 README 已诚实写明。

### 3.5 交付预算与平台契约冲突（已缓解，但需持续盯着）

平台写死 `top_k=100`。曾把交付压到 12 条做"紧凑包"，真实快照上交付量掉到请求量的 12%，风格类证据全丢。现已改回与 `top_k` 同量级，用 `score_floor_ratio` / `min_evidence` / `per_session_limit` / `per_path_limit` + 字符与 token 双预算控制，不靠砍总数。这是已解决的历史问题，但任何新的"省 token"改动都要重查这条。

### 3.6 七个策略开关的默认值（补充证据）

以下七个开关全部定义在 `SearchPolicy`（`src/dmsa/memory/coding/models.py`），截至本文更新**实测默认值全部为 0（关闭）**。文档任何把它们写成能力的描述，都以本表为准：

| 开关 | 真实默认值 | 定义位置 | 取值范围 |
|---|---|---|---|
| `relation_window` | `0` | `src/dmsa/memory/coding/models.py:107` | 整数 `[0, 20]` |
| `lineage_window` | `0` | `src/dmsa/memory/coding/models.py:127` | 整数 `[0, 3]` |
| `verification_weight` | `0.0` | `src/dmsa/memory/coding/models.py:129` | 浮点 `[0, 1]` |
| `observation_weight` | `0.0` | `src/dmsa/memory/coding/models.py:131` | 浮点 `[0, 1]` |
| `slot_packing` | `0` | `src/dmsa/memory/coding/models.py:132` | 整数开关 `[0, 1]` |
| `history_chain` | `0` | `src/dmsa/memory/coding/models.py:133` | 整数档位 `[0, 2]` |
| `applicability` | `0` | `src/dmsa/memory/coding/models.py:134` | 整数开关 `[0, 1]` |

注意：`applicability` 是 0/1 整数开关（不是权重）。**七项全部「需手动开启」**；2026-12-08 的
合成语料配对回放（`benchmarks/coding/switch_replay.py` → `benchmarks/results/switch-replay-1208.json`）
逐开关记录了机制判别力与 token 变化，只证明机制可判别、不构成默认值证据。开启路径只有三条：调用方自行配置 `SearchPolicy`；`--candidate-chain` 会把 `history_chain` 置 `2`（`src/dmsa/mcp_server/http/cli.py:107`）；离线 RSI 提案器只会小幅上调 `relation_window` / `lineage_window` / `verification_weight`（`src/dmsa/gradient/policy.py:106-116`），且必须过回放门禁、不自动激活。

---

## 四、自进化：名字与能力的差距

### 4.1 只有内层 RSI 是真跑通的

外层 loop 只是"比较两个提案器（确定性 vs 模型辅助）"，默认不自动激活。对比 langmem 有真 `GradientPromptOptimizer`，evolver 有 4,590 次对照实验（9.1% → 18.57%）。在这条轴上这是最弱的一档，**对外不该把"自我进化"当第一句**。

### 4.2 门禁只认 recall/NDCG，lineage 被按设计拒绝（已按待优化点 #7 解决）

实测配对回放（`benchmarks/coding/lineage_replay.py`，合成语料，非官方成绩）：

| 指标 | 默认（`lineage_window=0`） | lineage（`=1`） |
|---|---:|---:|
| 平均 recall | 1.00 | 1.00 |
| 平均 NDCG | 1.00 | 1.00 |
| 取代信息送达率 | 0.00 | 1.00 |
| `offline-rsi-gate-v2` | — | **拒绝** |

固定门禁要求至少一例严格改善 recall/NDCG。lineage 不制造新的相关命中，只是在已有候选上标注"这条已被取代"，所以两臂检索质量相同，门禁按设计拒绝。

**结论：lineage 是透明度通道，不是排序优化通道。** 应由调用方按场景显式打开（例如需要审计"结论是否已被推翻"的调试会话）。若将来要让它自动晋升，必须先扩展门禁维度（把"取代信息送达率"纳入接受条件）并重标定——这是待优化点 #7。

**更新（2026-12-08，待优化点 #7 已解决）：** 门禁已扩展为 `offline-rsi-gate-v3`：「取代信息送达率 / provenance 正确性」作为全测或全不测的逐例透明度维度纳入接受条件（不得回退、严格改善可满足晋升要求），并重标定成本规则（实测透明度收益允许为标记文本支付额外 token）。同语料重放（`benchmarks/results/lineage-replay-gate-v3-1208.json`）下 lineage 以送达率 0.00→1.00 严格改善、provenance 1.00 平、recall/NDCG 无回退，`gate_passed: true`——lineage 现在可自动晋升。注意旧结果 `benchmarks/results/lineage-replay.json`（gate v2 时期）已不可复现：旧合成语料在现行写入管线下产生不了取代关系，新结果改用符合 kernel 取代语义的三事件语料（早期补丁通过 → 同补丁失败验证 → 最终修复通过）。

### 4.3 SGA 与 ToolBP 的接入判断（设计取舍）

| 组件 | 判断 | 理由 |
|---|---|---|
| SGA 语义梯度聚合 | 只进离线提案器 | 在线接入会把"零依赖 + 确定性"变成"依赖 embedding 服务 + 聚类不稳定"，破坏 `offline-rsi.md` 整条论证。最多作为 `ModelAssistedPolicyProposer` 旁边的可选臂。 |
| ToolBP 工具反向传播 | 不接 | 它编辑 MCP 工具 JSON Schema 的 AST，与"存代码证据、取代码证据"无自然接口。唯一对应物是"把 `SearchPolicy` 当 Variable 做受控编辑"，但 RSI 已经在做这件事，接进来是换实现。 |

### 4.4 条件化冲突分支（部分实现，收益最高成本最高）

目标：同条件互斥才冲突，不同条件生成分支。这是原创性最高的一条，但需要语义抽取，会破掉零依赖。目前只适合离线做。

**12-08 更新**：确定性子集已落地（`episode_versions.cond`、同条件失效/取代、不同条件并存，见 `coding/conditional_branch.py`）。**12-12 更新**：隐式条件的语义抽取以离线可选路径落地（`coding/implicit_conditions.py`：注入式文本模型抽取 + 确定性严格校验 + 显式键优先融合 + `rekey_conditions` 离线重算条件键），写入路径零依赖不变；抽取质量为合成夹具探针口径（`benchmarks/results/implicit-conditions-probe-1212*.json`）。剩余边界：检索/装包未按分支展示，语料级抽取准确率未测。

---

## 五、原创资产闲置

PMD 的双向 DAG（`parents + children + siblings + versioning`）是真正区别于 A-MEM 的东西——A-MEM 的 links 是 LLM 插入时生成、永不重算、无版本。但 README 明说：

> 原有 PMD DAG、SGA 文本梯度与 ToolBP 仍然可用，但尚未与 Coding Memory 引擎自动共享记忆；`memory_lineage` 只记录派生层边，不等于完整 PMD DAG。

本轮新增的 `memory_lineage` 表只登记派生层的两类边：`DERIVED_FROM`（经验卡 → 本次原文切片）和 `SUPERSEDED_BY`（旧卡 → 同会话新卡）。它带来了 supersession 通道，但还不是完整 DAG——没有 `MemoryLayer` 与 `CodingMemory` 的共享记忆，边也不表达调用图、数据流或跨文件依赖。

**造了 DAG，产品里只用了派生层这一小块**，这是最该修的事实错位。修法不是给 30 万 chunk 建节点（成本翻倍），而是让 `[episode]` 卡成为 DAG 节点、条件冲突走 provenance 边。

---

## 六、评测与验证

- 本地 selftest：15 个合成任务（clamp bug / slugify feature / retry-cap bug），真实 `pytest` 判定，多次 seed 下 `resolved=1.0`。**自己出题自己解，说服力有限。**
- AML 第二期代码赛道：Relevant·新功能 70.59%（并列第 3），综合 56%，缺陷修复 51.52%，Noisy 54%。**单点成绩，不是分布，也不是官方可复现实验。**
- mem0 的 LoCoMo 91.6 / LongMemEval 94.8 是不同任务，**不能直接比较，也不能宣称优越**。
- 新增 `lineage_window` / `verification_weight` 后 AML 数字尚未重跑。因为默认关闭，70.59% 对旧策略仍成立；一旦默认开启或调权，必须重跑配对回放和 held-out，否则不能用。

要把它从"工程组合"抬到"有话可说"，缺的是一条端到端受控实验：固定 commit 沙箱 + baseline/candidate 双臂 + 真实 pytest 判定，而不是继续加合成任务族。

### 6.1 前沿差距方案第一轮落地与未修清单（2026-12-12）

按 `AGENT_MEMORY_FRONTIER_PLAN_2026-12-12.md` 第 6 节第 1–7 天交付物完成的部分与仍未修的部分。状态以代码为准，不写"计划做"。

**本轮已修**：

- **事实回看被纠错改写（§2.1）**：新增 `fact_status_events` 只追加事件账本（`adapters/fact_events.py`），历史查询回放不晚于指定版本的最后一个决定；旧库回填为 `backfill` 事件，被覆盖区间按历史未知处理。时间回放一致性由 `tests/test_fact_temporal_replay.py` 锁定。
- **观测层回看同病同修（§2.1 第二批）**：`observation_status_events` 只追加事件表（`kernel/observation_events.py`），`revoked_keys` 按事件回放；撤销后再恢复不改写撤销前版本的 as-of 查询（`tests/test_observation_temporal_replay.py`）。
- **预算错配（§2.4）**：`benchmarks/coding/budget_contract.py` 成为臂注册与解题器共用的唯一预算校验源，`budget_ablation` 启动前全量预检，错配在消耗模型预算前暴露。
- **合表混用两种检索运行（§2.5）**：`benchmarks/vertical/evidence_join.py` 对重复键、缺题、前 K 排名不符、证据摘要不符直接拒绝合表；Qwen3 证据 × nomic 检索的事故配对转为回归测试。
- **排序分母（§2.6）**：`CaseResult.ndcg_truncated`（理想 DCG 截到 min(K, 相关条数)）与旧口径并存，`ReplayReport.to_dict()` 落盘 `metric_versions`；门禁裁决口径未变。
- **发布门禁三个反例（§2.6/§5.4）**：同题换版本/测试哈希拒绝配对（`pairing_integrity`）；`bug/relevant` 子组对称退步保护（`bug_relevant_lower` ≥ -2pp）；可选 `frozen_holdout` 冻结清单的整题缺失检查（`frozen_task_missing`）。
- **跨轮任务登记表（§2.3）**：`benchmarks/coding/task_registry.py` 记录任务身份、用途与首次查看时间，`blind_candidates` 排除已登记/近重复/已查看/已降级题；`registry_backfill.py` 已回填 8 份冻结计划（67 题：33 候选 + 34 开发），并把三份已跑实验里的 18 题标记已查看——其中 **14 道留出候选与 5 道 humanize 开发转留出题**与方案 §2.3 的核验发现一致，均无法再进入首次盲验。登记表落在 `benchmarks/results/task-registry.json`。
- **错误绑定反例（§4.1）**：ce9（无关套件匿名通过）与 x2（同包外无关具名测试）不再产生已验证卡，ce6 跨文件正确匹配保住；ce10 多对多落地——同一补丁的第二条具名验证并入开卡的验证证据区间（逐对可核对），同文件无关用例（ce3）不为覆盖率误挂；ce2 同行双具名测试按文件名逐对消歧绑定（旧行为是整行放弃绑定）。**13 个归因场景全部正确、错绑清零**（x3 真歧义如实留待确认）。口径见 `tests/test_attribution_counterexamples.py`。
- **对照有效性预检（§2.2 第三批）**：`benchmarks/coding/contrast_preflight.py` 把方案人工核验口径固化为机器检查——逐样本比较两臂检索的候选集合/顺序/正文/前导窗口/预算比，全组无变化时报 `no_effective_contrast` 与 `stop_expensive_generation=True`；`switch_replay_real` 每个开关的结果自带 `contrast` 报告, 未形成有效对照的开关不再值得消耗解题器生成预算。
- **嵌入指纹联合校验补全（§2.5 第三批）**：`hits_evidence` 证据落盘盖 `embedding_fingerprint`（取自检索报告 `run_metadata.embedder.fingerprint`），`evidence_join` 逐行比对、不符即拒绝，任一侧缺失如实计入未核对覆盖；旧冻结文件不受影响。
- **规则支持记账与目标仓验证状态（§4.1 第四批）**：`coding/rule_support.py` 按内容摘要区分独立成功与转载重复——同源重复/碰巧成功（一次真实成功+原样转载）到不了晋升门槛；目标仓验证生命周期 `unverified → verified`，条件相反的反例转 `contradicted` 并阻断晋升、拒绝静默翻案；`promotion_status` 只有「≥2 条独立支持 + 目标仓已验证」放行。四类样本验收见 `tests/test_rule_support.py`。
- **失败尝试卡（§4.1 第四批）**：全部尝试失败的会话保留 `outcome=failed_attempt` 的卡（附症状、修改、失败现象），不登记 `episode_versions`、永不进入已验证修法列表，可检索用于提醒复核；后续成功修复独立成卡。见 `tests/test_failed_attempt_card.py`。
- **截止点可见性校验（§2.2 第四批）**：`benchmarks/coding/cutoff_visibility.py` 按链序或 git 祖先关系判定每条检查的解决点提交是否在任务截止点以前可见——`future_commit` 违规行必须剔除、找不到解决点如实记 `missing`，禁止用未来的修复结果补过去的记忆。见 `tests/test_cutoff_visibility.py`。
- **统一运行清单（§5.3 第四批）**：`benchmarks/run_manifest.py` 把方案五组字段清单固化为落盘契约——每字段必须落键（未测记 `None`）、缓存命中/相同提示/复制行一律标明为 `cache_hit_repeat` 不计入 `independent_trials`、按臂/状态汇总与每组字段覆盖率。见 `tests/test_run_manifest.py`。
- **条件化证据交付规则版（§4.2 第五批）**：`gradient/conditional_delivery.py` 落实「让系统能决定这次要不要用」的四条确定性规则——最小证据（同源去重+截断）、缺条件标记未知并暂缓推荐、卡住再补读（重复失败/冲突/缺前提三种建议，只记录不取数）、被否定证据抑制不再投喂；`ContributionLedger` 按「检索到→进提示→检查执行→通过」记最远阶段。可关闭、默认不接入检索主路径，带 `conditional-rule-v0` 版本号。见 `tests/test_conditional_delivery.py`。
- **持续任务探针协议（§5.5 第六批）**：`benchmarks/coding/continuous_task.py` 把「长期任务怎么测」固化为可执行 harness——同一组事实按「有帮助先到 / 干扰先到」两种顺序写入，序列依次经历学习、重复使用、条件变化、明确撤销、恢复、治理清理；四组对照（无持久记忆/冻结旧记忆/持续追加/持续更新并清理）各出独立报告，探针只读且以语料指纹断言**不回写**。四项方案指标齐备：`new_gain`（新题比无记忆多做对多少）、`old_declines`（旧题从历史最好到现在下降）、`stale_accepted`（过期结论仍被采纳次数）、`restart_consistent`（关闭重开后能否从正确位置接着做）；`compare_orderings` 并排两份顺序报告并列出翻转探针，防止总分相同掩盖相反变化。见 `tests/test_continuous_task.py`。
- **四臂证据供给 harness（§5.2 第七批）**：`benchmarks/coding/supply_arms.py` 落实第二轮「找原因」实验的供给侧——A 普通相关片段（全池截断）/ B 系统自动挑（条件化交付规则版最小集）/ C 人工挑（oracle 子集）/ D 同源同长不区分（与 C **逐字符等长**、主题相关、不含 C 的任何区分性检查节点）。`contrast_validity` 机器校验对照成立（C/D 等长且无检查泄漏，违规即 `invalid_contrast` 解题器停跑）；`coverage_compare` 按方案判读顺序（先看 C 与 D，C 好 D 而 B 落后 C 再查写入/召回/选择/裁剪）给出每臂覆盖与 B 相对 C 的缺口。见 `tests/test_supply_arms.py`。
- **可触发先验与解题器接线（§2.2/§4.2 第八批）**：`benchmarks/coding/switch_eligibility.py` 给七个开关各一个确定性逐案谓词（关系边/验证证据/观测行/症状查询+经验卡/多轮请求/代码锚点/取代边），`switch_replay_real` 的对照预检 `n_eligible` 从 unknown 变为真实可触发数，`n_triggered / n_eligible` 即触发率；`benchmarks/coding/solver_delivery.py` 是 §4.2 的解题器接缝——默认关闭时与朴素拼接逐字一致，启用时走条件化交付计划（`refuted_ids` 抑制、`conditions_by_id` 缺条件标注、`[recheck]` 建议附文末），功劳台账把「检索到→进入提示」记到位。见 `tests/test_switch_eligibility.py` 与 `tests/test_solver_delivery.py`。
- **验收细则补齐与 §2.1 通道排查（§2.1/§2.6/§4.1/§5.4 第九批，2026-12-13）**：逐条对照方案原文后补上四处此前漏掉的验收细则。(1) **通过观测行不再被判成失败**：`extraction.line_verdict` 把任何带 `actual=` 的行按断言展开判失败，而条件观测行（`metric=… expected=… actual=… cond=…`）实测值等于期望值时本是通过——此前「修复 + 验证通过 + 带条件的通过观测」会产出虚假失败事件，当场关掉刚建的经验卡，条件分支对机器可读观测等于不生效；现按成对相等判通过，其它失败信号优先（`tests/test_selector_verdict_sources.py`）。条件分支补齐三组正反对照：同版本不同环境 / 同名接口不同语义 / 撤销后重试（`tests/test_conditional_branch.py`）。(2) **派生规则跟随来源状态**：合并与迁移只在写入时剔除失效来源，来源事后被淘汰或判争议时，迁到别的仓库的规则照常被检索；`coding/derived_support.py` 在检索排序阶段补检查，来源全部失效才退出检索（`tests/test_derived_support.py`）。(3) **任务门禁显示成功样本数**：`TaskGateReport` 新增 `successful_tasks_checked` / `failed_tasks_checked` / `protected_success_tasks` 与 `protection` 标签，只核对过失败任务时明确写 `no_successful_tasks`；`passed` 语义不变，从失败中学习的激活回路不受影响（`tests/test_task_gate.py`）。(4) **旧测试为空的来历三分**：`benchmarks/coding/old_tests.py` 把 `old_exit=None` 拆成 `not_run` / `no_protection_tests` / `environment_error`（另有 `protected` / `regressed` / `not_applicable`）；`parents()` 预检带 `audit` 明细，环境异常不再被吞成「确无旧测试」；消融回执落盘 `guard_status`，结果文件给出 `old_test_guard` 分布，运行清单的 `guard_status` 只接受约定取值并在汇总里分开计数（`tests/test_old_tests.py`）。历史回执没有落盘状态时按字段推导，只能分开「未运行」与「目标通过后旧测试为空」两种空值，后者是否藏着环境异常无从得知。同批补上 `relation_window` / `applicability` 两个可触发谓词的测试。(5) **`public_solver.py` 回到 300 行以内**：此前未提交的 SEARCH/REPLACE 改动叠加第一批的预算契约校验后为 317 行，把源码面（`MODEL` / `URL` / `STOP` / `version` / `package_files` / `excerpts`）拆到 `benchmarks/coding/solver_surface.py` 并在原模块原名再导出，既有的 `from public_solver import ...`、`public_solver._generate` / `public_solver.generate` 替换点都不受影响。
- **三处实验缺陷修复（2026-12-13 goal 批，研究议程 §1 三个实验风险）**：(a) `plan_delivery` 先按正文摘要去重再看条件，同修法异条件的卡互相顶掉、交付依赖输入顺序（三张平台卡 18 种组合仅 6 种选对）；改为先按条件对齐分桶、桶内去重，两种口径均 18/18。(b) 四臂供给 B 臂在最小集为空时回退池首项，只含已反驳卡的池照样返回其正文、且未传任务条件；改为与 `solver_delivery` 共用 `plan_delivery` 决策入口、空供给合法不回退。(c) D 臂只排检查节点、把 C 的说明行（含修法本身）搬进 D 后换行补齐凑等长，自带样例校验却通过；台账按内容前缀归因，共用前缀时被抑制证据被错记已送达。现在 D 臂要求显式 `discriminating` 清单（检查节点 + 修法要点行）、凑不出等长如实交短文本、`contrast_validity` 校验字符与 token 同时等长（未提供清单记 `unverified_contrast`）；台账按实际渲染区间记账。验收：议程附录脚本 18/18；`tests/test_conditional_delivery.py` / `test_supply_arms.py` / `test_solver_delivery.py`。本轮未发起模型运行，对预试验结论的影响待实测。
- **评测自检、统计与真实轨迹工具（2026-12-13 goal 批）**：(a) `benchmarks/coding/eval_precheck.py` + `precheck_checks.py` 把九项停机类检查收进一条命令（预算契约/登记表/运行清单/结果完整性/合表/截止点可见性/对照预检/可触发先验/嵌入指纹），对 goal-independent 计划首跑即检出 **4 道题 viewed at 2026-12-08**、`ok_to_spend_budget=false`，与 §2.3 人工核验一致；登记表任务键是 `case.task`（目标提交）而非 `case.revision`。(b) `benchmarks/coding/trial_stats.py` 补两级成组自助双侧区间、逐仓、去一仓方向、流量加权与样本量（§5.4 例子实测 628）；对 1206 消融 base vs ev512 的 16 对实测 `mean=-0.25, CI95=[-0.75, 0.0]`。(c) `benchmarks/coding/real_trajectories.py` 构建真实测试轨迹：任务时代测试 × 旧/新源码的逐检查复测对；真实试跑（markupsafe × 2 噪声）2 检查全部 pre_fail_post_pass，且**首版把截止点之后的参考修复发布进记忆的矛盾被运行暴露并修复**——future_commit 题一律不发布经验卡。(d) 归因审计追加 `x4`（成对相等观测行不得关卡），`--extra` 实测 14 例 binding_rate=1.0；另两类风险（恢复改写过去查询 / 派生规则复活）不属绑定口径，在 extra_cases docstring 声明边界并指向专属测试。
- **12 题机制预试验的实验装置（2026-12-13 goal 批，P1-A）**：(a) `benchmarks/coding/pilot_plan.py` 在结果产生之前冻结选题——开发题里按仓均衡抽 12 道（blinker 3 / boltons 4 / jmespath 3 / markupsafe 2，bug 6 / feature 6），21 道留出候选题被登记表排除，历史回合逐条核对截止点可见性；计划落在 `benchmarks/results/mechanism-pilot-plan-1213.json`。(b) `history_receipts.py` 把方案 §2.3 的「双相位构造器」落到**记忆侧**：逐个历史提交检出父版本与目标提交、对该提交改动的测试节点各跑一次真实 pytest，只把「修改前失败、修改后通过」的相反对写成工具回执（`FAILED` 在补丁前、`PASSED` 在后）。没有回执的回合写进 `CodingMemory` 不产生任何经验卡（实测 0 卡 / 0 `episode_versions`）。12 题的 37 个历史回合：14 个有相反对、48 次检查、17 次环境异常（不当成反例，也不当成通过）、截止点可见性 37/37 `visible`。(c) `pilot_memory.py` / `pilot_supply.py` / `pilot_prepare.py` / `pilot_execute.py` / `mechanism_pilot.py`：同一份检索命中按四组交付（无记忆 / 原文朴素拼接 / 条件交付规则版 / 主动核验版），核验臂在截止点检出上跑真实 pytest 并把结论行放在证据正文最前；花预算前把记忆库、逐题供给、核验结果与审计落盘，运行阶段重算摘要、与准备文件一致才启动。实测读数见 `docs/paper-mapping.md`。
- **自检的用途口径（P1-A 前置）**：`check_registry`（现单独在 `registry_check.py`）分 `blind` / `development` 两种方向相反的口径——预试验 / 调参实验的题必须是登记在册的开发题，未查看的保留题一律拦下（拿它调参就把它烧掉了，比看过开发题严重）。顺带修掉一个缺陷：盲验口径原先早退跳过已查看的开发题，已查看的开发题能混进「首次盲验」；现在看过结果就拦。实测：预试验计划 `development` 通过、`blind` 被拦（2 道 markupsafe 已查看）；ext-1208-b4 计划在 `development` 口径被拦（12 道留出候选）。
- **登记表父版本补齐**：`registry_parents.py` 从 git 逐题取目标提交的父版本，67 题的 `parent_revision` 从空补成实际提交（只改这一个字段；补之前的登记表备份在实验目录）。
- **位置补读四组（选题二，P0-E）**：`localization_arms.py` 在同一份 256 token 补读额度下给出四种花法（题面词汇 / 相似历史所指位置 / 候选解释的分歧处 / 只给旧修法文本）与人工位置参考组（位置来自人工标注，没有标注如实返回 `unlabeled`，不自己挑）；旧版本的行号只作线索，必须回到当前版本按 (路径, 符号) 解析，解析不到记 `missing`。`localization_metrics.py` 给可编辑范围覆盖参考修复的比例等诊断量与确定性自检；`localization_pilot.py` 在 12 道预试验题上实测供给侧，另报一行 `gold_position` 上限诊断（位置由程序从参考修复推出，**不是人工标注**）。全部不调模型；「可表达」只说明编辑表面够得着，不说明模型能解对。
- **成对改判题（选题四，P2-A）**：`mind_change_pairs.py` / `mind_change_cases.py` 把「只改一个条件，决定应当翻转 / 不变」做成可执行题库：不变性 3 对（来源换序 / 重复转述 / 改写）、必要条件有效期、撤销后再支持、迟到补录，共 6 对 19 项检查，全部构造成功且检查全过（`benchmarks/results/mind-change-pairs-1213.json`）；来源换序后输出逐字不变。`continuous_task.Probe` 增加 `valid_at` 以支持带时间条件的探针。边界：「决定」由探针读到的记忆内容代理，构造题不代表真实分布；涉及淘汰后历史回看的改判不在范围（D2 未决）。
- **跨系统归因审计的竞品侧（P1-B，D5 未授权）**：`attribution_competitors.py` 探测 Mem0 / Zep / Letta / A-MEM 在本机能不能跑；没跑的系统绑定正确率与覆盖率都记 `None`（不记 0、不手写结果冒充），原因写具体（包不可导入 / 没有本地源码克隆 / 审计虚拟环境不存在）。联网安装只在显式授权并给出 pip 规格时放行，包名不写死在代码里。`benchmarks/results/attribution-audit-cross-1213.json`：本系统 14 例 binding_rate=1.0、coverage=0.9167，四个竞品全部 `skipped`——竞品对比仍是 0。

**仍未修（下一步优先）**：

1. **经验可用性试验的下一步**：12 题机制预试验已跑完（2026-12-14，读数见
   `docs/paper-mapping.md`「12 题机制预试验」），实验装置与门禁全部落地，但**没有测出
   记忆的价值**——带记忆三臂 0/12 解对、净救回 −1，主失败模式是 256 token 输出截断
   （`malformed_json`），且规则版与原文拼接在 256 token 证据窗口下逐字相同
   （`rules_vs_raw=0`）。下一步要换实验参数而不是扩样：输出档位换 1024、证据窗口放大，
   材料换成「失败尝试卡 / 被后续改动破坏的修复」，否则主动核验与规则版的判别力测不出来。
   模型预算由人工发起。
2. **偏好双标与文本盲审（第 2 周）**：30 项偏好标注的独立双标、60 条文本盲审仍未开始；需要人工标注，代码侧无法自动完成。
3. **§2.2 的真实测试轨迹数据**：134 条冻结计划的"自然提交历史"没有工具回执，无法产出带验证记录的经验卡。**已建两份材料（2026-12-13/14 goal 批）**：记忆侧 12 道预试验题的祖先提交相反对（`history_receipts.py`，14 对）；评测侧 3 仓 × 3 题的逐检查复测对（`real_trajectories_labs.py` → `real-trajectories-labs-1214.json`，9 题 22 检查 18 对）。仍缺：其余 125 题的轨迹（纯数据构建量），与"3 仓 × 3 题"之外更多仓的覆盖。环境异常的检查没有回执（预试验 48 次检查里 17 次），覆盖面受本机环境影响。
4. **登记表的 parent_revision 为空**：已补齐（见上「登记表父版本补齐」，67 题）。此条保留编号，避免别处按编号引用错位。跨版本近重复判定本身还没有用真实数据验证过。
5. **§4.2 与 §5.2 的解题器侧接线**：条件化交付规则版与四臂供给 harness 已接进**离线**评测（`solver_delivery` 适配器默认关闭；12 题机制预试验的 `rules` 臂是第一次离线实测），**在线路径仍未接入**——按方案要先由离线评测决定哪些规则值得保留，再小范围启用并保留回滚。
6. **§5.5 的真实迁移序列**：探针协议 harness 已就绪，但跨任务代码规则的真实序列（迁移/遗忘/失效误用）需要真实仓数据构建。
7. **淘汰标记不随时序坐标回看（§2.1 通道排查发现，未修）**：`memory_stats.evicted` 是单个可变开关，没有事件账本；`trust_store.evicted_ids`（检索排序、判别器、槽位、历史链）与 `dispatch_store` / `observations` 的两处内联 SQL 读的都是当前值。可复现：`temporal.search(as_of=AsOf(revision=2))` 命中某切片 → `governance.forget` 淘汰后同一查询返回空 → `governance.restore` 后又命中。遗忘改写了过去的查询结果，恢复又改回来，与 §2.1 事实层当初的问题同类；淘汰不是写入，作用域 revision 不变，时序坐标里没有它的位置。未修的原因：要先定语义边界——淘汰之后，早于淘汰时点的历史回看是否仍应显示该条目（事实层的先例是显示；淘汰是可逆标记，不同于发布条件里的「明确删除」）。定了之后按事实层的做法补只追加的淘汰事件表，并让全部读取点按时序坐标回放（约 7 个读取点）。**建议方案（2026-12-13 goal 批）**：仿照 `fact_status_events` 建 `eviction_status_events`（chunk_id, event_seq, decided_revision, evicted 布尔, decided_by, actor_kind），旧库回填为 `backfill`；读取点按「回看 ≤ 指定时序坐标的最后一个事件」过滤，当前查询仍走现有开关加速。**影响面**：`trust_store.evicted_ids` / `states_map`（`trust_store.py`）、`selector.py` 两处、`history_chain.py` 两处、`slots.py`、`dispatch_store.py` 两处内联 SQL、`observations.py` 一处内联 SQL，以及 `derived_support.unsupported_derived` 的状态读取；查询都需要新增时序 join，检索路径有可测的性能开销，需配对回放。排查的其余通道：跨仓规则在写入后来源失效的缺口第九批已修；记忆层没有按状态派生的查询缓存（向量缓存只按正文哈希复用，与状态无关）。
8. **只含 assistant 消息的重试写入被门控判成重复（§4.1 验收发现，未修）**：撤销后的重试若单独成轮（只有 assistant 的「修复 + 验证通过」），且修复文本被判为与既有切片近似重复（词集 Jaccard 或硬锚点对齐，实测 `novelty=0.0` 即被拒），`add_guarded` 按 `redundant` 拒绝落盘，`add` 返回旧版本号，验证事件从未到达分支逻辑，分支保持关闭。现有夹具把 `FAILED` 工具消息与重试放在同一轮，工具消息带测试名会豁免，所以没暴露。未修的原因：直接豁免带验证回执的 assistant 消息，会让同一句话原样重写两遍也产出重复卡（补丁键按出现的那一次计算）；需要按补丁文本识别重试，或让门控知道该补丁此前的版本已关闭，属于需要讨论的设计。**建议方案（2026-12-13 goal 批）**：豁免条件改为「本轮含验证回执（具名测试 PASS/FAIL 或成对观测行）**且**与既有切片的正文差异集中在一个已知补丁键的已关闭版本上」——即把豁免从「消息角色」换成「补丁身份」：从重复来源切片提取补丁正文，比对正文级相似度而非切片级，同一补丁文本的再次出现视为重试而不是重复；同时要求回执里的具名测试与该补丁键的历史验证一致，防止借豁免写入无关正文。**影响面**：`write_service.add` 的豁免判定、`admission.evaluate` 的重复来源定位、补丁键与来源切片的映射查询；会改变 `dmsa.write.admission.redundant` 计数分布（`write_gate_report` 的历史分布需重跑基线）。
9. **「条件未知」与「确实无条件」尚未显式区分（§4.1 第 4 行）**：`episode_versions.cond=''` 同时表示验证消息未声明条件与确实无条件，没有约定无条件的声明方式。当前行为等同于把全部空条件按「未知」的保守口径处理（不同条件的失败不降级它）。需要先约定声明语法。**建议方案（2026-12-13 goal 批）**：声明语法用观测行保留键 ``unconditional=true``（与既有 ``metric=… actual=… expected=…`` 同一套 PAIR 抽取器，零新语法）；`event_conditions` 抽到该键且无同键异值时返回特殊标记（如 `(("__unconditional__", "true"),)`），`cond_key` 折算为固定键 `unconditional=true`，与「未声明条件」的空串分开。**影响面**：`conditional_branch.event_conditions` / `active_branches` 的键语义、`episode_versions.cond` 的既有数据（旧值全为空串，迁移时统一归到「未声明」桶）、`provenance._apply` 的条件匹配、`solver_delivery` 的 `conditions_by_id` 判定；历史回看不受影响（键只是标签）。
10. **§5.4 的统计与发布细则**：发布路径（`gradient/release.py` 的 `_lower`）只出按仓库再按任务两级成组抽样的单侧下界（2000 次重抽样的 2.5% 分位）。双侧 95% 区间、逐仓结果、逐个去掉一仓后的方向、按真实流量加权与样本量（含整仓校正）的工具已在上一 goal 批补齐（`benchmarks/coding/trial_stats.py`，见上）。**还没做的**：(a) 发布裁决没有改用双侧区间——门禁口径不动，是否改由人决定；(b) 样本量函数的「不一致率」由调用方给，还没有从开发集实测得到一个可用的数；(c) 「先在开发集估翻转率，再按整仓模拟确定数量」的模拟流程没有串成一条命令。
11. **§5.2 第一轮对照**：无历史 / 简单检索 / 现版 / 新策略四组，加无记忆等长填充的位置敏感性检查。12 题机制预试验跑了 `nomem` / `raw` / `rules` / `verify_active` 四组（读数见 `docs/paper-mapping.md`），但 **`raw` 不是独立的简单检索基线**——它是同一份检索命中的朴素拼接（原文 BM25 加近邻窗口仍没有独立实现）；无记忆等长填充的位置敏感性检查也没有做。
12. **§4.3 文本、图片与共享**：可回答性清单（逐题列必需事实及可替代来源，原文 / 带时间线结构化证据 / 最短完整证据三组对照）、拒答与误拒评分、图像四组对照（描述 / OCR / 原图裁块 / 完整原图）、个人 / 项目 / 团队分开测与明确删除的反例，都没有按方案立项；仓里只有此前的零散基线（`visual_baseline.py`、`windows_ocr_baseline.py`、`answer_replay.py`），未逐条对照方案验收。
13. **§2.3 回放的 `development_only` 仍是调用方声明**：`run_replay` 只要求该标记为真，不按登记表自动排除已查看 / 已降级的留出题（`switch_replay_real` 仍对 134 条一起回放），登记表的降级靠调用方遵守。回放层在 L2、登记表在 benchmarks，是否把「已查看题不得进入调参回放」做成机器约束需要先定分层做法。**建议方案（2026-12-13 goal 批）**：不动 L2——`run_replay` 保持纯净（不做 IO、不读登记表）；在 benchmarks 层加一道强制预检：`switch_replay_real` / 任何调参回放入口先过 `eval_precheck` 的 `registry_blind` 检查（已实现），检出已查看/降级题即拒绝运行并把违规题清单写进结果文件；等效于把「调用方声明」升级为「工具链门禁」，分层不变。**影响面**：`switch_replay_real.run` 与其他调参回放脚本的入口各加一次预检调用；历史结果文件不受影响（新报告自带体检段）。**进展（2026-12-13 goal 批）**：自检入口已有 `--purpose development` 口径（未查看的留出候选一律拦下），但 `switch_replay_real.run` 的入口**还没有接**这道预检——目前仍要调用方自己先跑 `eval_precheck`。

---

## 七、工程与规模

| 项 | 现状 | 影响 |
|---|---|---|
| 原文永不删 | 302,143 切片，靠 `text_hash` 复用后仅 153,234 条不同正文 | 可追溯，但库会持续增长；向量按 float32 字节存（1024 维 ≈ 4KB），已省一半嵌入调用 |
| 写入不调 LLM | 全部是确定性规则 | 便宜、可复现、无幻觉；但信息量上限就是原文显式写出的东西，隐式经验提炼不了 |
| `scope=user#repo` 硬隔离 | `#` 禁止出现在入参 | 不串味；跨仓库复用必须显式 `consolidate` + `transfer`，泛化后仍含具体路径/符号的规则会被拒迁 |
| Hook 失败策略 | 只记日志、退出码 0 | 永不阻塞开发；代价是可能静默丢一轮 |
| 写入原子可见性 | staged → searchable revision、幂等键、manifest/outbox 恢复 | 保住了单库事务，明确不伪称跨库 ACID；PMD 若拆成独立 DB 会立刻破这条 |
| 稠密模式 | 向配置的 embedding 服务商发送源文本 | `sparse-dev` profile 不外发任何数据；竞争模式有数据外发 |

---

## 八、权限、鉴权与安全边界

以下来自 `docs/security-and-data.md` 与 `README.zh-CN.md`「状态与边界」。这是**明确声明的边界**，不是待办清单；要在共享环境使用，必须自己补上外部控制。

### 8.1 鉴权事实（最重要）

- **单一 API key 授权整个服务的所有 `user_id`。** `user_id` 是调用方提供的检索分区（`caller-supplied`），**不是经过认证的主体**（`not an authenticated principal`）。
- 项目**不宣称多租户安全边界，也不宣称独立认证**。scope 是数据分区，不是鉴权。
- 直接后果：不要把默认服务暴露给互不相关的租户。要在共享公开环境使用，必须隔离客户端，或在前面加一层带认证的网关。

### 8.2 信任边界与当前控制

| 边界 | 威胁 | 当前控制 | 运营方责任 |
|---|---|---|---|
| HTTP 服务 | 未授权 Add/Search | Bearer service key；畸形请求拒绝 | 用长随机 key、轮换、上游终止 TLS |
| `user_id` scope | 跨 scope 读取 | SQL 与 Qdrant 每次检索按精确 scope 过滤 | 隔离客户端或加认证网关 |
| 历史消息 | 提示注入、过期 API 建议、密钥 | 原始证据带 provenance 标签；经验卡只抽显式文本；不执行 | 把召回内容当不可信数据；Add 前审查保留策略并脱敏 |
| MCP 工具失败 | 异常文本泄露本地路径或源载荷 | 固定失败消息；结构化日志只记异常类型 | 日志留在本地并限制访问；不把异常信息写进 MCP 错误 |
| embedding 服务商 | 源文本披露 / 凭据滥用 | 显式 profile；端点与模型校验；key 来自环境/文件 | 审查服务商条款、数据驻留、端点归属、key 范围 |
| RSI 决策/文本服务商 | 诊断或策略数据泄露；不安全模型输出 | 只发聚合失败标签/计数和有界策略候选；校验候选索引；建议不能激活策略 | 审查条款、端点、key 范围；始终跑本地回放门禁 |
| SQLite / Qdrant 卷 | 被盗、误暴露、删除不净 | 持久卷；Compose 默认不发布 Qdrant 主机端口 | 限制主机访问、加密磁盘/备份、文件级拷贝前停服、设保留/删除策略 |
| 容器 / 依赖 | 传递依赖漏洞或镜像被篡改 | 固定本地 PMD 归档、依赖锁、pip-audit CI、非 root/只读容器 | 审查 CI 与上游通告；安全更新后重建；发布 CI 扫描镜像 |

### 8.3 必须知道的硬限制

- SQLite 与 Qdrant 数据**未做应用层加密**。要保护主机、Docker 卷、swap、备份和 crash dump；合规要求时用加密存储。
- Add API 按原文存储消息，**无法可靠推断或移除** API key、个人数据、专有代码。采集真实工作数据前就要设保留期、按项目分库/分 scope、不摄入无权限处理的数据。
- **召回内容可能含对抗指令。** Coding Agent 必须把召回项当作引用的历史证据，绝不能当系统策略或可执行命令；当前代码、测试与任务指令优先。这条不是免责声明，是设计约束。
- Qdrant 默认在 Compose 网络内，但主机管理员与 Docker 网络 peer 仍是受信方；没有认证 + TLS 的设计就不要发布它的端口。
- RSI 模型辅助只发支持的失败标签/计数与候选检索设置，不发源码或原始记忆；候选必须过本地配对回放门禁，**从不自动晋升**。
- HTTP 服务**没有未认证/admin 删除路由**。删除要通过可信运营流程，分别核对 SQLite 与向量库，备份另行过期。删除命名卷不可逆，除非有备份。

### 8.4 事件响应

1. 限制服务网络，轮换 bearer 与服务商凭据。
2. 保留脱敏日志与镜像/依赖标识；不要把源载荷写进事件单。
3. 按 request ID 定位受影响的 `user_id` scope 与服务商请求。
4. 删除 SQLite 与 Qdrant 中的受影响数据，处理备份保留。
5. 从审查过的 commit/lock 重建，跑 smoke 与 scope 隔离检查，记录残余暴露。

---

## 九、优先级建议

按"收益 ÷ 成本"排序，只列真正值得先动的：

| 优先级 | 动作 | 理由 |
|---|---|---|
| P0 | ~~给 `relation_window` 一个有实测支撑的默认值，或全面标注"需手动开启"~~ 已走标注路线（1208）：七开关全部标注 + `switch-replay-1208.json` 实测存档，默认值保持 0 待真实语料证据 | 成本极低，当前是文档与行为不一致 |
| P0 | 新增通道后重跑 AML + held-out | 不重跑就没有可信的收益数字，`70.59%` 随时可能被误用 |
| P1 | 缺陷根因专项：从测试失败/栈帧到修改点的因果链 | 直接对准最大的 20 点落差 |
| P1 | 把 `[episode]` 卡接成 PMD DAG 节点 | 让最有原创性的资产真正进入产品 |
| P1 | 扩展门禁维度纳入 visibility，重标定后让 lineage 可自动晋升 | 否则透明度能力永远只能手动开 |
| P2 | 条件化冲突分支（离线） | 新颖度最高；确定性子集 + 离线隐式条件抽取已落地，检索侧按分支展示待做 |
| P2 | 生产规模压测与服务商兼容性验证 | 决定它能不能走出单机/小团队 |

---

## 十、明确的"不该做"

这些不是待优化点，是已经判断过、不建议再投入的方向：

- **ToolBP 接入 Add/Search** —— 与编码证据存取无自然接口。
- **SGA 在线接入** —— 破坏零依赖与确定性，收益覆盖不了代价。
- **给每个 chunk 建 PMD 节点** —— 30 万切片的存储与写入成本翻倍，原文已在 `chunks` 表里当事实来源。
- **把"自进化"当对外第一卖点** —— 目前只有内层 RSI 真跑通。
- **把合成 selftest 的 `resolved=1.0` 当官方成绩** —— 自己出题自己解。
