# Coding Memory 扩展能力

本文覆盖 CodingMemory 在基础检索之上新增的一组工程能力：写入门控与遗忘淘汰、条目
信任模型与因果归因、端到端有效性度量、程序性记忆、团队作用域与写冲突仲裁、多跳
迭代检索与召回解释、记忆合并与跨仓库迁移、稠密混合检索与重排、时序 as-of 查询。

基础检索（切片、FTS5 三元组、通道融合、证据装包、仓库分区）见
[Coding Memory 证据检索](coding-memory.md)。

这些能力全部是工程增强，不是论文已验证的创新点，也不构成编码成功率的实证结论。
它们的可测边界写在每节末尾。

## 写入门控

`coding.admission` 在写入前判断一次请求是否值得进入记忆。比较用词项集合的 Jaccard
相似度：英文按词切分，中文按二元字组切分，不依赖分词器，也不把整段文本当成一个词项。

判定结果只有六种，每种都带可解释的原因：

| 原因 | 含义 | 是否落盘 |
|---|---|---|
| `novel` | 与既有记忆不重复 | 是 |
| `idempotent` | 同一 request 已写入（幂等重试） | 否，直接返回原 revision |
| `empty_content` | 没有可用文本 | 否 |
| `transient_noise` | 全部内容都是命令/调试输出且无结构锚点 | 否 |
| `redundant` | 与既有条目近乎重复且同一位作者 | 否 |
| `conflict_candidate` | 近似重复但来自另一位作者 | 是，并登记一条待仲裁的写冲突 |

`transient_noise` 由 `coding.noise` 的确定性特征判定：有命令/调试输出信号
（shell 提示符、PING/rtt、毫秒延迟、HTTP 状态行、退出码、real/total 计时等）、
没有任何路径/符号/测试引用/代码围栏/文件名锚点，且信息密度低——短句（≤60 字符）
还必须带瞬态标记（刚才/ping/now…），长文本须至少 60% 非空行是调试行。
`redundant` / `conflict_candidate` 除词集 Jaccard 外还包括跨语言/跨表述重复：
一边中文为主、另一边 ASCII 为主，数字/路径字面量签名完全一致，且较少一侧归一化
（去大小写与 `_`/`-` 差异）的硬锚点（含大写、数字或下划线的标识符，至少 2 个）
是另一侧的子集时判为重复。同语言换述判重留给可选的语义视图，不在零依赖范围内。

`CodingMemory.add_guarded(...)` 返回 `AdmissionResult(revision, decision)`；
`AdmissionDecision` 带 `admitted` / `reason` / `novelty` / `duplicate_of` / `rival_author`。
原来的 `CodingMemory.add(...)` 语义不变，返回 scope revision。

阈值由 `SearchPolicy.admission_similarity` 给出。门控只在有明确理由时拒绝写入：
同义重复被抑制，但跨作者的相反结论不会被当成噪音丢掉。

## 遗忘衰减与淘汰

`coding.trust` 定义条目信任度，只由可核验的观测驱动：

- 曝光（`retrieved`）：条目被检索返回过；
- 确认（`confirmed`）：反馈显式把该来源标为相关，是最强的正向证据；
- 反驳（`contradicted`）：条目出现在失败轨迹的召回集合里，且失败类型指向召回内容本身有错；
- 验证（`verified`）：任务成功时该条目仍在证据集中，是弱正向证据。

信任度不落库，由观测计数在读取时推导：基线为 `0.5`，每条确认 `+0.15`、每条反驳
`-0.1`、每条验证 `+0.05`，夹在 `[0.02, 1.0]`；再按距上次使用的时间做 30 天半衰期
衰减。没有被观测到的条目保持中性，只有明确的负面证据才会低于中性值。

衰减以**整日**为粒度：半衰期是 30 天，秒级抖动对排序没有实际意义，却会让同一查询
在跨秒时给出不同分数——回放门禁就分不清策略改动与时钟漂移，使用者也复现不了
上一次的检索结果。因此同一天内信任度恒定，跨天才衰减。

曝光来自检索路径本身：stdio MCP 的 `search` 在返回结果后调用
`MemoryGovernance.record_exposure(...)` 记账，把「被捞出来过」变成可核验的观测。
检索排序时信任度以乘子形式进入分数（`SearchPolicy.trust_weight`，默认 `0.02`，
范围 `[0, 1]`），中性条目系数为 `1.0`，因此信任调整不会压过词面与稠密信号。

信任从「记录」升级为「状态」：`trust_state(stat)` 把观测计数归类成条目状态——淘汰 >
争议 > 可信 > 中性。连续反驳不少于 2 次且超过正向证据才判为 `disputed`，单次反驳只降
排序乘子、不改变状态，避免一次误判就把条目踢出交付。状态进入四条决策路径：

- **装包**：争议条目与已淘汰条目一样不进证据交付，原文仍可按 ID 追溯；
- **合并**：争议与已淘汰切片不作为合并、迁移的来源，被反复反驳的经验不借派生条目升格；
- **淘汰**：争议状态本身是淘汰信号，不受信任阈值保护（见下）；
- **冲突处理**：冲突列表附带双方条目状态供仲裁参考，仲裁结论又写回信任计数。

`MemoryGovernance.forget(user_id, repo, floor=0.1, min_age_days=30)` 淘汰长期未被使用
且信任度低于阈值的条目；争议条目不受 `floor` 保护，但 `min_age_days` 使用年限门槛照旧
生效，活跃使用中的争议条目不会被立刻清掉。淘汰只打标记不删原文，原文仍可按 ID 追溯；
`MemoryGovernance.restore(...)` 可以取消标记让条目重新参与检索。被淘汰的条目不再进入
检索结果。

## 条目级因果归因

`gradient.attribution` 把显式反馈与任务结果映射到条目级的信任更新。它只消费 Agent
明示的信号，不从失败反推根因：

- 反馈中被点名的条目记为「已确认」；
- 失败类型明确指向召回内容本身有错时（`coarse_chunk`、`identifier_confusion`、
  `stale_evidence`），召回但未被点名的条目记为「已反驳」；
- 「证据不足」类失败（`exact_miss`、`missing_context`、`missing_relation`、
  `missing_structure`）不构成对召回条目的反驳——缺什么和召回错了是两回事；
- 任务成功把该轨迹召回的条目记为「已验证」，任务失败不产生任何归因。

`attribute_trace_feedback(db, scope, trace_id, outcome, kind, relevant_ids)` 与
`attribute_trace_task(db, scope, trace_id, outcome)` 按轨迹的仓库子域定位分区后写入
条目统计，返回 `{"status": "applied" | "no_recall", ...}`。两者已经接进主链路：
`RetrievalFeedbackStore.feedback_with_attribution(...)` 在保存反馈时调用前者，
`IntegratedRSI.record_task_result(...)` 在保存任务结果时调用后者，因此归因不依赖调用方
额外记账。轨迹不存在或没有召回内容时返回 `no_recall`，不做任何条目级更新。

## 端到端有效性度量

`gradient.effectiveness.measure_effectiveness(path, scope)` 度量记忆是否真的起作用，
分两侧：

- 检索侧：`label_recall` 是反馈里被确认有用的证据有多少真的出现在当次召回里；
  `hit_precision` 是召回集合里被确认有用的比例。
- 任务侧：真实任务结果按「记忆把被确认有用的证据送到了任务上」（`delivered`）与
  「记忆没送到」（`undelivered`）分组，给出两组的任务数与成功率。

任务侧是观察性对比（观测谁拿到了有用证据），不是受控 A/B，报告里用 `observation`
字段显式标注口径，不宣称因果。样本不足或链路缺失时如实留空（`None`），不用别的口径
补齐；没有任何样本时 `labeled_traces` 为 0，各比率为 `null`。

## 程序性记忆

事实型记忆回答「发生过什么」，程序性记忆回答「下次该按什么顺序做」。
`coding.procedures` 用确定性规则从会话里抽取流程，只认显式的有序步骤、前置条件与
验证说明，不推断未写出的步骤：步骤行必须匹配数字编号或常见列表符号，且至少两条；
标题优先取 Markdown 标题，其次取首条用户消息首行。少于两条步骤或没有标题时
`build_procedure` 返回 `None`，`CodingMemory.add_procedure(...)` 也返回 `None`，
不落盘。

`Procedure` 带 `title` / `steps` / `preconditions` / `verification` / `trigger_terms` /
`paths` / `outcome`。有验证行时 `outcome` 记 `reported_success`，否则记 `unknown`——
自述不会被升级成已验证事实。

检索用 `procedure_terms` 展开词项：ASCII 词元加上中文 2 gram 与 3 gram，因此「缓存」
这类两字查询能精确命中流程索引，不必退化成子串匹配。`CodingMemory.search_procedures(query,
user_id, top_k=3, repo="")` 返回 `ProcedureMatch`，其 `score` 是命中词项数，
`matched_terms` 列出真正命中的词项。

## 团队作用域与写冲突仲裁

个人作用域里近似重复的写入是噪音，门控直接拒绝。团队作用域里同一个问题会被不同成员
各写一遍，双方可能给出相反结论——这样的近似重复不是噪音而是待仲裁的分歧：写入被保留
并登记为冲突候选，由仲裁决定哪一方是权威版本。

`coding.teams.team_scope(team_id, repo="")` 返回带 `team:` 前缀的共享作用域键，
成员共享同一证据空间，仓库子域依旧隔离。前缀保证按个人清理数据时不会误删团队证据。

仲裁结论同时是信任证据：被保留的一方记「已确认」，被否定的一方记「已反驳」，因此
冲突解决会立刻反馈到检索排序，而不是停在一条待办列表里。

| 结论 | 处置 |
|---|---|
| `keep_new` | 保留新写入（记确认），既有写入记反驳 |
| `keep_rival` | 保留既有写入（记确认），新写入记反驳 |
| `keep_both` | 两者并存，不做信任惩罚 |

`CodingMemory.conflicts(user_id, repo, status="", limit=20)` 列出 `WriteConflict`，
`CodingMemory.resolve_conflict(user_id, conflict_id, resolution, repo)` 返回
`ConflictResolution`（含 `applied` / `confirmed` / `contradicted`）。重复仲裁同一条冲突
不会重复记账，直接返回已关闭的结论。

## 多跳迭代检索与召回解释

单跳检索只按用户原话召回，原话与真实代码标识符对不上时会漏掉证据。
`coding.multihop` 在首轮命中之后，用命中证据的路径与符号做有界扩展，再召回一轮，
让同一处代码的其它证据有机会进入结果。扩展是有界的：每轮取前 `SEED_HITS`（3）条命中的
路径与符号，单轮最多补 `MAX_EXPANDED_TERMS`（8）个扩展词，原查询里已有的词会被跳过。
扩展词只来自已有证据的路径与符号，不引入外部模型，因此结果完全可复现。

扩展只影响「召回到哪些候选」，不改变打分口径：最终排序仍按原查询的特征与原策略计算，
因此多跳结果与单跳结果可比。跳数上限为 3（`MAX_HOPS`），超过三跳后新增候选迅速收敛，
成本却线性上升。

`CodingMemory.search_explained(query, user_id, top_k, policy=None, repo="", hops=1)`
返回 `RecallExplanation`：

- `rounds` 记录每一轮用了什么查询、补充了哪些词、召回到多少候选；
- `items` 逐条给出 `channels`（命中通道）、`matched_terms`（真正出现在正文、路径或符号里的
  查询词项）、`paths`、`symbols` 与一句人读的 `reason`。

## 记忆合并与跨仓库迁移

`coding.generalize` 把带具体路径与符号的经验泛化成可跨仓库复用的规则。泛化只做确定性
的文本替换：正文里出现的具体路径换成 `<path>`，具体符号换成 `<symbol>`。替换之后仍然能
在正文里找到的具体标识算作泄漏，这类规则不允许迁移——在别的仓库里那些路径与符号指向
完全不同的代码。

分组口径是「泛化后正文完全相同」：同一条经验在多次会话里换了具体文件，泛化后落到同一个
规则键上，从而被合并成一条；正文不同的经验不会因为共享某个关键词而被并到一起。
规则键是泛化正文的 SHA-256，相同规则得到相同键。

`CodingMemory.consolidate(user_id, repo, min_group=2, limit=500)` 把重复出现的经验合并
成一条通用规则，派生条目保留全部来源 ID，原始证据不被删除；同一规则重复合并是幂等的，
`ConsolidationReport.skipped` 指出已经合并过的规则。

`CodingMemory.transfer(user_id, source_repo, target_repo, limit=500)` 把不含具体路径与
符号的通用规则复制到目标仓库的子域。被拒绝的规则与泄漏项在 `TransferReport.skipped` 里
列出（`repo_specific:<泄漏项>`）。派生条目的幂等键带上来源作用域，因此同一条规则从两个
仓库迁到同一个仓库时会各自留一条记录，不会被后一次迁移当成重复而丢掉来源。

### 规则支持记账与目标仓验证状态（2026-12-12 第四批）

`coding.rule_support` 落实 §4.1 泛化/迁移行的验收：多次成功拟提炼为通用规则时，
不能把同源重复的转载当成多次独立支持。

- **支持记账**：`classify_support(slices)` 按规范化正文的 SHA-256 把来源切片分成
  `independent_successes`（摘要互不相同的成功来源）与 `duplicate_repeats`（转载重复），
  非成功来源只计数不参与支持；`SourceSlice` 可带 `revision`（源版本）。
- **目标仓验证生命周期**：迁移后的规则在 `rule_verification` 表里从 `unverified`
  起步，显式确认转 `verified`；目标仓条件相反（`record_counterexample`）转
  `contradicted` 并阻断晋升——反例在案时支持记账不覆盖状态、`verify_rule` 拒绝
  静默翻案。规则可携带适用前提（`preconditions`）与反例清单。
- **晋升门**：`promotion_status` 只有「≥2 条独立支持 + 目标仓已验证」返回
  `ready`；单次成功或纯转载（碰巧成功的重复形态）返回
  `insufficient_independent_support`。本模块只记账与判门，不做自动晋升。

四类样本验收见 `tests/test_rule_support.py`：同源重复折叠为单一支持、独立成功累计、
碰巧成功（一次真实成功+多次原样转载）到不了门槛、目标仓条件相反阻断晋升。

### 失败尝试卡（2026-12-12 第四批）

全部尝试失败的会话不再丢失排错经验：验证事件失败且无开卡时，写一条
`outcome=failed_attempt` 的失败尝试卡（`episodes.FAILED_ATTEMPT_OUTCOME`），附症状、
修改与失败现象，字段级证据照常登记。它不登记 `episode_versions`（不参与取代/失效
传播），永不进入已验证修法列表，仅可检索用于提醒复核；后续真正的成功修复独立成卡，
失败卡不被取代。验收见 `tests/test_failed_attempt_card.py`。

### 条件化证据交付的规则版（2026-12-13 第五批，方案 §4.2）

`gradient/conditional_delivery.py` 落实「让系统能决定这次要不要用」的**可关闭规则版**：
纯规则引擎，只消费交付视图与调用方提供的任务上下文，不触库、不接入检索主路径
（比赛与对外默认策略冻结；在线使用先只记录建议，验证后再小范围启用）。

- **最小证据**（`plan_delivery`）：同源重复只保留一个代表（内容摘要去重），
  被否定的证据整体抑制（`suppressed_ids`，不再重复塞给模型），最小集按
  「有效结论 → 排除性检查 → 条件来源」截断（上限 `MINIMAL_SET_LIMIT=3`），
  过期锚点排在未过期之后；
- **缺条件标记**：带条件的经验卡在任务上下文缺少对应取值或取值相反时转入
  `conditional_unknown` 并列出 `missing_conditions` —— 标记未知、暂缓推荐补丁
  （不入最小集），而不是当作无条件下结论投喂；
- **卡住再补读**：重复失败 ≥2、新旧结论冲突、缺关键前提三种信号各自产出
  `RecheckRequest` 建议（读当前实现/跑相关检查/先确认条件）；只记录建议，
  不自动取数；
- **按证据分配功劳**：`ContributionLedger` 记录每条证据「检索到 → 进入提示 →
  检查被执行 → 最终通过」的最远到达阶段。台账只记录发生了什么，不估计因果
  贡献 —— 只有替换实验能估计增量价值；单次任务失败产生待查线索，不直接推翻事实。

`EvidenceUnit.from_hit` 从检索命中解析结局与检查节点，构成薄适配层。验收见
`tests/test_conditional_delivery.py`。解题器侧经 `benchmarks/coding/solver_delivery.py`
接成一个可关闭的适配器（默认关闭，逐字等于朴素拼接），**在线主路径仍未接入**；12 题
机制预试验的 `rules` 臂是它的第一次离线实测（读数见 `docs/paper-mapping.md` 的
「12 题机制预试验」一节）。规则版是否保留，仍以离线评测为准。

**三处实验缺陷修复（2026-12-13 goal 批，研究议程 §1「三个实验风险」的落地）**：

- **交付顺序无关**：`plan_delivery` 原先先按正文摘要去重、再看条件 —— 同一修法、
  条件各不相同的卡（如 linux/macos/windows 三张平台卡）会互相顶掉，正确平台的卡
  只在部分输入排列中入选最小集（18 种组合仅 6 种，附录脚本可复现）。改为先按
  条件对齐分桶（对齐 / 条件未知）、再在**桶内**去重；`missing_conditions` 排序
  输出。修复后正确平台的卡在全部 18 种组合里都入选；预筛对照仍为 18/18。
  「先筛条件再去重」保留为强而便宜的对照基线。
- **空供给合法**：`supply_arms.build_arm` 的 B 臂原先在最小集为空时回退到池首项
  —— 池里只有已反驳的卡时，计划把它抑制了，供给却仍返回其正文。B 臂现与
  `solver_delivery` 共用同一决策入口 `plan_delivery`，任务条件显式传入；最小集
  为空就是空供给（`n_units=0`），不回退。
- **区分性内容显式化与台账按渲染区间**：D 臂原先只排除 C 的检查节点，把 C 的
  说明行（可能带着修法本身）搬进 D 再用换行补齐凑等长 —— 自带样例里 C/D 等长
  但 D 含修法，校验却通过。现在 `build_arm(ARM_D, ...)` 要求调用方显式给出
  `discriminating`（检查节点 + 修法要点行），D 臂排除其中任何一项；凑不出等长
  就如实交短文本，不再补齐；`contrast_validity` 校验字符与模型 token（`estimate_tokens`）
  **同时等长**，未提供清单时如实记 `unverified_contrast` 而不是默认通过。
  `solver_delivery` 的功劳台账改为**按实际渲染区间**记账：拼接时记录每条证据的
  起止位置，截断后起点在文本内的算「进入提示」（含部分进入），完全被截掉的不计；
  不再做内容前缀匹配 —— 共用 64+ 字符前缀的两条证据里，被抑制的那条不再借前缀
  错记成已送达。验收见 `tests/test_supply_arms.py`、`tests/test_solver_delivery.py`、
  `tests/test_conditional_delivery.py`。

### 主动核验版供给与核验结论标注（2026-12-13 goal 批，评测臂）

`benchmarks/coding/pilot_supply.py` 的 `verify_<policy>` 臂在规则版之上多一步：按策略
（`active` / `random` / `cheapest` / `always` / `never`，见 `check_policies.py`）在预算内挑
检查，在**截止点检出**上各跑一次真实 pytest，结论行放在证据正文最前，占同一份证据预算。
三种结论如实标注：失败 = 历史失败复现（`reproduces`）、通过 = 已修好（`already_fixed`）、
其余 = 检查不可用（`unavailable`——环境异常既不当成反例，也不当成通过）。

- **标注而不抑制**：「已修好」的记忆不整条拿掉，只在正文前加一行结论。祖先修复在截止点
  代码上几乎总是已经存在，把它们整条抑制等于「一律拒用」——那正是研究议程要检验的
  反例（降低误用是否只靠一律拒用）。结论行本身告诉模型这条修法已在当前代码里，不要
  当成待应用的补丁。功劳台账记到「检查已执行」。
- **成本与信息需求都是代理量**：成本 = 检查节点 id 的字符数，信息需求 = 条件 / 结果的
  不确定度再按名次衰减；没有实测耗时。
- **有出处的补读**：被核验的记忆所指的补丁位置（旧版本的路径与 hunk 上下文符号）回到
  当前截止点检出里按 (路径, 符号) 解析成一段可编辑源码，额度与既有补读相同；解析不到
  就不补读（`resolved=False`），不猜位置。测试文件里的锚点不作补读目标。

它是评测臂，没有接入任何默认路径。在 12 题预试验的材料上，核验结论**全部是「已修好」**
——经验卡只从成功的修复产生，修复提交又在截止点之前——所以这种材料检验不出主动核验
的判别力（读数见 `docs/paper-mapping.md`「12 题机制预试验」）。

### 位置补读四组与成对改判题（2026-12-13 goal 批，选题二 / 选题四）

**位置补读**（`localization_arms.py` / `localization_metrics.py` / `localization_pilot.py`）：
同一份 256 token 补读额度的四种花法——题面词汇、相似历史所指位置、候选解释的分歧处、
只给旧修法文本——加人工位置参考组（位置来自人工标注；没有标注如实返回 `unlabeled`，
不自己挑）与 `gold_position` 上限诊断（位置由程序从参考修复推出，**不是人工标注**）。
纪律：旧版本的行号只作线索，必须回到当前版本按 (路径, 符号) 解析，解析不到记 `missing`。

定位器（`SourceReader.read(target=...)`）的行为决定了位置能给多少：它从作用域内**与
题面词项相交的未展示行**里挑命中点，再向两侧交错扩展到预算为止。所以位置给对了，窗口
也未必够得着修复行。`localization_pilot` 在 12 道预试验题上把这件事量了出来：基线面上
参考修复完整可表达的只有 2/12 题（79 个编辑目标 hunk 里 29 个够得着）；四种花法没有
一种让任何一题变为可表达，相似历史所指的位置一次都没落在当前题的修复行上；位置给对
（`gold_position`）也只到 3/12 题、43/79 个 hunk，卡在「每题最多补读 2 段」与「窗口够
不着」。无关编辑量与耗时没有量。「可表达」只说明编辑表面够得着参考修复，不说明模型
能解对，也不排除其他等价解法。

**成对改判题**（`mind_change_pairs.py` / `mind_change_cases.py`）：每道题是一对「只改一
件事」的事件序列，**两题都符合预期才算配对成功**——永远输出相同答案的系统不能靠稳定
性拿分，永远改口的也不能靠多变拿分。`Pair` 构造即校验（`single_change`：至多替换或增删
一条写入 / 决定，或只换顺序；探针、标记与读必须逐字相同），违反就抛 `MindChangeError`。
四类——不变性（来源换序 / 重复转述 / 改写）、必要条件有效期、撤销后再支持、迟到补录
——共 6 对 19 项检查，确定性运行全部通过（`mind-change-pairs-1213.json`）。「决定」由
探针读到的记忆内容代理（正确的决定需要看到什么 / 不能再看到什么），「转去核验」无法由
事实通道区分；构造题不代表真实分布，涉及淘汰后历史回看的改判不在范围（D2 未决）。
验收见 `tests/test_mind_change_pairs.py`、`tests/test_localization_arms.py`、
`tests/test_localization_pilot.py`。

## 稠密混合检索与重排

`coding.hybrid` 在普通检索之上做两件事：

1. **融合**：词面通道沿用 RRF 名次折算，稠密通道改用批内余弦相似度的极值归一。语义上
   更接近的证据拿到的稠密分明显更多，而不是只按名次先后拿到几乎相同的分数。稠密分折算
   到同一个 RRF 单位后与词面分相加，因此混合分与既有检索分同量纲，可以直接叠加经验分、
   证据质量调整与信任乘子。
2. **重排**：跨通道一致命中的条目小幅上调，与更高排名条目近乎重复的小幅下调，调整幅度被
   `rerank_delta` 夹住。只有前 `rerank_depth` 名候选参与重排，深度之外的分数保持不变。

`HybridPolicy` 单独承载混合检索特有的参数（`dense_weight` / `agreement_bonus` /
`redundancy_penalty` / `rerank_delta` / `rerank_depth` / `dense_min_similarity`），
不写进 `SearchPolicy`，因此 RSI 的基线与回放样本不受影响。

`CodingMemory.search_hybrid(query, user_id, top_k, policy=None, repo="", hybrid=None)`
返回 `HybridResult`，其中 `items` 给出每条证据的通道贡献（`contributions`）、一致通道数
（`agreement`）、稠密相似度与重排增量（`rerank_delta`）；`dense_available` 如实报告稠密
通道是否真的参与——没有嵌入器或没有候选时为 `False`，不做静默回退。

## 时序 as-of 查询

`coding.temporal` 提供两种互补的坐标：

| 坐标 | 来源 | 覆盖范围 |
|---|---|---|
| `revision` | `requests.revision`，作用域内每次成功写入递增 | 历史完整 |
| `timestamp` | `memory_stats.created_at`，条目写入时刻的 Unix 秒 | 只有带统计行的条目 |

写入时每条切片都会同步建立一条中性统计行（`first_revision` 与 `created_at` 一并落库），
因此时间戳口径通常覆盖全部新写入条目；统计表建立之前写入的旧库数据不在该口径的可见
范围内，此时应改用 `revision`。

`AsOf(revision=..., timestamp=...)` 至少要给一个坐标，两个都给时取交集；取值为空、负数
或非整数时抛 `CodingMemoryValidationError`。

**过滤必须在 SQL 层完成**：候选限额是按通道截断的，如果先召回再过滤，较新的证据会先把
名额占满，较旧的目标证据反而被挤出候选集。因此 `as_of_filter` 直接生成 `EXISTS` 子句
拼进各通道的 WHERE，所有通道（精确、稀疏、子串、锚点、稠密）统一生效。

`CodingMemory.search_as_of(query, user_id, top_k, as_of, policy=None, repo="")` 返回
`TemporalResult`，其中 `scope_revision` 是作用域当前的写入序号，便于确认「回看到哪一步」。
普通 `search(...)` 的行为不变。

两个边界需要注意：

- 远端向量索引没有时间维度，因此 as-of 查询会把远端候选请求放宽 4 倍
  （`AS_OF_DENSE_WIDENING`），再用 `rows_by_ids(..., as_of)` 在 SQLite 侧按时间过滤，
  避免未来条目从远端漏进来。SQLite 仍是事实来源。
- 同一条消息的邻居切片与父切片共享同一个 request 与 `created_at`，因此不过滤；
  关系扩展邻居可能来自更晚的写入，需要过滤。

## 可测边界

以上能力都由确定性规则实现，不调用模型、不执行文本中的命令，也不把推断或自述升级为
事实。它们的收益只能由代理噪声基准与真实 Coding Agent 配对任务测量：

- 写入门控的抑制比例、淘汰命中率需要在留出集上测；
- 信任度与因果归因的正确性可以由单测覆盖，但「信任提升是否带来更好的排序」需要配对回放；
  `benchmarks/coding/trust_replay.py` 已从 `trust_weight=0.02` 起步逐档测量「信任调整导致的
  换位率」，但语料是自建合成对照，只证明机制可判别，不估计真实分布，默认值保持 `0.02`
  （需手动开启更大权重）；
- 有效性度量的任务侧是观察性对比，不能替代受控 A/B；
- 合并与迁移的泄漏判定是确定性文本规则，不能替代人工审阅；
- 混合检索与多跳的重排收益需要固定语料上的配对检索测量；
- 同名异义 / 过时版本 / 相反条件三类针对性干扰的「误导记忆率与最差噪声切片」见
  `benchmarks/coding/targeted_noise.py`（确定性合成语料、每类 gold+noise 配对、
  `official_score` 为 null，只证明干扰可判别，不估计真实分布；干扰均无取代/条件
  标记，对应真实语料里的无标注干扰，检索侧误导率不等于解题器任务损失）；
- 稠密 ANN 与 SQLite 精确扫描的同题对照、10k/100k/1M 切片查询 P95 曲线见
  `benchmarks/coding/ann_vs_exact.py`（确定性哈希嵌入合成语料，`official_score` 为 null，
  只证明两条通路可对照，不估计真实分布；精确扫描受 `dense_scan_limit` 上限 100000 约束，
  超限即 `DenseScopeTooLargeError`，1M 规模如实记录该产品边界而不是绕过）；
- as-of 查询的正确性由「查询层过滤而非召回后过滤」的回归测试保证。

任何一项都不构成论文实验结论，也不声称提升编码任务成功率。

## 事实层同键撤销与 re-promote

参照 TEPA（2608.07429）：同键新证据与活跃先例冲突时**撤销**旧先例，而不是 append-only
并列或查询时 last-write-wins——在完全反转场景下后两者都低于无记忆基线。DMSA 的原文仍是
append-only，supersede 原先只作用在 `[episode]` 卡层；现在同键有效性替换扩展到
`temporal_facts` 事实层（`adapters/fact_supersede.py`），键为 `(subject, relation)`。

- **参与撤销的只有无界状态断言**（`valid_until` 为空）。有界时间窗（`from A until B`）是
  覆盖层，不撤销长期事实——「显式临时区间结束后恢复长期事实」语义保持不变。
- **冲突 = 同键、不同 value、写入序号严格先后**。新断言不带起始日期时按「最新表述」撤销
  全部冲突旧断言（含未来计划态，这是有意简化）；新断言带起始日期时只撤销不早于它的旧
  断言，起始更早的时间串行（计划迁移）保留，由查询期的有效期排序分流。
- **撤销不删原文**：只在 `fact_status` 侧表写当前状态（`revoked` / `active`）与决定序号，
  `fact_history` 返回同键全集含已撤销行，供审计与纠错；`repromote` 是 re-promote 通道，
  `revoke` 是显式撤销通道（事实不存在时抛 `CodingMemoryValidationError`）。
- **撤销决定带 revision，不回溯**：as-of 序号早于决定序号的查询仍能看到旧事实。
- **同 revision 的并列矛盾保留出处**，不互相撤销；双向判定（撤销旧状态/被更新状态撤销
  自己）使乱序回填的终态与顺序写入一致。

## 派生事实支持边与失效传播（F2）

`adapters/fact_support.py` 落实 F2 的后半段：「撤销强依赖唯一支持边后派生事实转
stale，有独立支持则重算，弱依赖转 uncertain」。派生关系不自动推断，由上层在派生时用
`record_support(db, scope, derived_mid, derived_body, supports, strength)` 显式登记
（`strength` 只有 `strong` / `weak`，前提与派生事实都必须已存在于 `temporal_facts`）。
前提状态变化（同键撤销、显式 `revoke`、`repromote`）自动沿支持边传播：

- **有落地支持 → `recomputed`（重算）**：存在活跃前提，且沿支持边回溯能落地到无派生的
  活跃前提——支持边成环或整条链失效都算无支持，环不会自我维持；
- **强依赖且无落地支持 → `stale`（失效）**：查询剔除（`active_filter` 连同 `revoked`
  一起排除），待恢复后重算；
- **仅弱依赖且无落地支持 → `uncertain`（存疑）**：查询保留但不升级。

显式 `revoked` 是更强的人工决定，传播不覆盖；`recompute(...)` 是补登记支持后的显式
恢复通道。传播逐层级联直到稳定，决定带 revision，与事实层撤销同一套 as-of 语义。

## 事实状态事件账本与按版本回看（2026-12-12）

`fact_status` 每条事实只留一行当前状态，后续决定会覆盖前一决定——恢复一条旧事实后，
历史回看会跟着改写（方案 `AGENT_MEMORY_FRONTIER_PLAN_2026-12-12.md` §2.1 在临时库
复现：rev2 撤销 Paris、rev3 纠错恢复后，回看 rev2 会错误地出现原文）。修复
（`adapters/fact_events.py` + `coding/schema.py`）：

- **`fact_status_events` 只追加**：每次状态决定各留一行，含 `event_seq`（同一事实的
  决定追加顺序，回看排序键）、`decided_revision`（决定归属的写入版本，回看过滤键）、
  `state`、`decided_by`（依据）与 `actor_kind`（`system` 自动归位/传播 /
  `explicit` 显式撤销/复活/重算 / `backfill` 旧库迁移回填）。派生事实的传播决定
  同样逐条入账。
- **回看语义**：历史查询取 `decided_revision <= 指定版本` 的最后一个事件决定有效性；
  没有事件视为初始活跃。`fact_status` 当前行保留、只加速最新查询，回看不再读它——
  rev3 的纠错不再改写 rev1/rev2 的查询结果与来源。
- **旧库历史未知区间**：迁移时把既有 `fact_status` 行回填为一条 `backfill` 事件，
  只证明「自该版本起状态如此」；被覆盖的更早区间没有原始事件，不做猜测重建。
- **验收**（`tests/test_fact_temporal_replay.py`）：多次撤销、恢复、迟到补录、双重
  支持、依赖级联之后逐版重查，每一步保存的查询快照与最终重放完全一致；方案原复现
  （Paris→Berlin→纠错）在 `CodingMemory` 全链路上回归。

观测层同病同修（2026-12-12 第二批，`kernel/observation_events.py` +
`coding/schema_events.py`）：`observation_status_events` 只追加事件表与
`revoked_keys` 的事件回放查询。撤销后再恢复（`revoke_observation` →
`repromote_observation`），撤销前版本的 as-of 查询不再被改写
（`tests/test_observation_temporal_replay.py`）；旧库观测回填为 `backfill` 事件，
被覆盖区间按历史未知处理。事件表结构与回填语句集中在 `schema_events.py`
（`schema.py` 行数超 300 上限后拆出）。

## 观测层同键撤销与 re-promote

事实层的同键有效性替换（TEPA，2608.07429）同样扩展到条件观测层
（`src/dmsa/memory/kernel/observation_lifecycle.py`）：

- **键 = `(session, metric, 条件集合)`；冲突 = 同键判定（passed）相反**。观测入库
  （`record_observation`，随 `CodingMemory.add` 自动触发）时双向归位：撤销判定相反的
  旧观测；若判定相反的更新观测已在场（旧库乱序回填）则撤销自己。同 revision 的并列
  矛盾保留出处，不互相撤销。
- **撤销不删原文**（原文在消息里），只写 `observation_status` 状态行；
  `observation_history` 供审计，`repromote_observation` 是显式纠错通道。
- **撤销决定带 revision**，只对其决定序号之后的查询生效：`condition_notes` 条件配对
  按查询口径（revision / timestamp / 当前视角）过滤已撤销观测，时间旅行回看不受影响。
- 言语撤回（「撤回上一条报告」）仍由查询期 `_correct` 按原语义处理，不落状态行。

与事实层的差异：观测没有支持边传播（观测不派生观测），冲突判定只看 passed 布尔，
不看 expected/actual 取值。**对检索质量与下游成绩的影响未重测**，不声称提升。

## 派生条目跟随来源状态（2026-12-13）

合并（`consolidate`）与迁移（`transfer`）把一组来源切片升格成派生条目，写入时由
`ConsolidationService._usable` 剔除被淘汰与已争议的来源。来源在派生条目写入**之后**才
失效的情形此前没有对应检查：迁到 B 仓库的规则在 A 仓库的全部来源被淘汰后仍照常被检索到
——正是 `_usable` 自己要防的「已失效的经验借派生条目重新进入检索」。

- **检查位置**：`coding/derived_support.py` 的 `unsupported_derived`，在检索排序阶段
  （`CodingRetriever.score_candidates`）与淘汰过滤并列调用；标准检索与稠密混合检索两条
  路径都经过这里。
- **口径**：一条派生条目的来源**全部**被淘汰或判为争议才退出检索；仍有一条来源可用就
  照常排序（规则正文仍被剩余来源支持）；非派生条目与没有来源记录的条目不在判定范围内。
- **跨作用域**：迁移的来源留在源仓库（`memory_transfers.source_scope`），合并的来源与
  派生条目同作用域（`memory_consolidations.user_id`），按来源所在作用域读 `states_map`。
- **口径边界**：状态取当前值，与淘汰标记本身一样不按时序坐标回看。
- **验收**（`tests/test_derived_support.py`）：迁移后来源全部淘汰 → 目标仓库检索不到该
  规则，目标仓库自己的证据不受影响；只淘汰一条来源 → 照常检索；恢复来源 → 回来；淘汰的
  是无关条目 → 不牵连；来源全部判为争议 → 与淘汰同等对待；同作用域合并条目走同一道检查。

## 淘汰标记的回看一致性（排查结论：未修，2026-12-13）

方案 §2.1 要求「同步排查观测状态、缓存和跨仓规则」。排查结论以代码为准：

- **观测状态**：已修（`observation_status_events`，见上）。
- **跨仓规则**：写入时的检查原有；写入后来源失效的缺口本次补上（上一节）。
- **缓存**：记忆层没有按状态派生的查询缓存（`vectors` 只按正文哈希复用嵌入，与状态无关）。
- **淘汰标记本身**：`memory_stats.evicted` 是单个可变开关，没有事件账本；
  `trust_store.evicted_ids` 与两处内联 SQL（`dispatch_store`、`observations`）读的都是当前
  值，不带时序坐标。可复现：写入两轮后 `temporal.search(as_of=AsOf(revision=2))` 命中某
  切片；`governance.forget` 淘汰它之后，同一个 as-of 查询返回空；`governance.restore` 之后
  又命中——遗忘改写了过去的查询结果，恢复又改回来。这与 §2.1 事实层当初的问题同类，
  只是换了通道；淘汰不是写入，作用域 revision 不变，时序坐标里没有它的位置。

未修：要先定「淘汰之后，早于淘汰时点的历史回看是否仍应显示该条目」这一语义边界，再给
淘汰补只追加事件表并让全部读取点按时序坐标回放。详见 `docs/OPEN_ISSUES.md` §6.1 仍未修
第 7 项。

