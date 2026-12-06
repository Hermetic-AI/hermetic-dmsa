# Paper Mapping — 论文对应关系

`gradient/integrated.py`、`gradient/feedback.py`：检索策略内循环的运行时集成，
将显式反馈、模型受限提案、固定回放门禁、版本启用及回滚连接到 CodingMemory。
该机制验证检索召回代理指标，不构成代码任务成功率的实证结论。

> hermetic-dmsa 的每个模块对应论文哪一章 / 哪个创新点。

## 论文 4 大创新点 vs hermetic-dmsa

| 论文创新点 | 论文章节 | hermetic-dmsa 模块 |
|---|---|---|
| **1. Provenance-aware Memory DAG** | 论文 §3 | `dmsa.memory` (4 个文件) |
| **2. 可微 Memory Schema（requires_grad）** | 论文 §4 | `dmsa.memory.layer` + `dmsa.types` |
| **3. SGA 文本梯度聚合** | 论文 §5 | `dmsa.gradient` (6 个文件) |
| **4. Tool-Use 反向传播** | 论文 §6 | `dmsa.toolbp` (5 个文件) |

## 模块 ↔ 论文详细映射

### L1 记忆层（论文 §3）

| 文件 | 对应论文 |
|---|---|
| `src/dmsa/memory/layer.py` | §3.1 MemoryNode 设计；§3.2 DAG 操作；§3.3 creator chain |
| `src/dmsa/memory/prompt_context.py` | §3.1 PromptContext 字段；§3.4 G1 验证 |
| `src/dmsa/memory/lineage_query.py` | §3.5 lineage 检索 API |
| `src/dmsa/memory/serialization.py` | §3.6 序列化 |

Coding Memory 的 `dmsa.memory.coding.experiences` 是面向开源工程记忆赛道的研究原型，
不属于上述论文已验证的 DAG/SGA 创新点。它从切片原文形成保守的 facet 视图并作轻量检索先验；
其效果须由代理噪声基准和真实 Coding Agent 配对任务测量，不应作为论文结果引用。
同层的 `coding.code_anchors` / `coding.anchor_store` / `coding.snapshot`（代码锚点抽取、
锚点召回通道、工程关系边、仓库符号快照与失效标注）与 `coding.skeleton` / `coding.evidence_pack`
（代码骨架段、邻居与关系扩展、预算裁剪）是面向编码赛道的工程增强：它们只把原文里已有的
结构事实显式化，不构成论文已验证的创新点，也不声称 coding 成功率提升。
`coding.ids.scope_key` 的仓库维度分区（`user#repo`）同样是工程隔离手段，用于让不同仓库的
证据、语料指纹与回放样本互不干扰，不对应论文创新点。
同层的 `coding.tokenize` 与 `coding.storage_queries` 稀疏通道（trigram 分词 + 标识符片段拆分 + 短词 LIKE 兜底）
是可检索性工程修正，同样不对应论文创新点，只影响召回通道的实现细节。
`coding.ranking` 的证据质量先验（目标路径补丁、已验证代码、失败尝试与过期写入降权）也是工程排序
修正，不声称论文实验结果或 coding 成功率；其效果只能由代理噪声基准和真实 Coding Agent 配对任务测量。

同层新增的一组工程能力——写入门控与遗忘淘汰（`coding.admission` / `coding.governance` /
`coding.trust` / `coding.trust_store`）、条目级因果归因与端到端有效性度量
（`gradient.attribution` / `gradient.effectiveness`）、程序性记忆（`coding.procedures` /
`coding.procedure_store` / `coding.procedure_service`）、团队作用域与写冲突仲裁
（`coding.teams` / `coding.team_service`）、多跳迭代检索与召回解释
（`coding.multihop` / `coding.recall_service` / `coding.explanation`）、记忆合并与跨仓库迁移
（`coding.generalize` / `coding.consolidation_*`）、稠密混合检索与有界重排
（`coding.hybrid` / `coding.hybrid_service`）以及时序 as-of 查询
（`coding.temporal` / `coding.temporal_service` / `coding.search_flow`）——同样全部是面向
编码赛道的工程增强，不构成论文已验证的创新点，也不声称 coding 成功率提升：
它们只把已有轨迹里的显式事实（写入内容、召回结果、反馈、任务结果）组织成可核算的
治理与检索能力，实现口径与可测边界见
[Coding Memory 扩展能力](algorithms/coding-memory-extensions.md)。

### L2 梯度聚合（论文 §5 SGA）

| `src/dmsa/gradient/policy.py`, `replay.py`, `replay_models.py`, `model_advisor.py`, `replay_gate.py`, `task_results.py`, `task_gate.py`, `diagnosis.py`, `meta_evolution.py` | 离线检索候选与多目标配对门禁（召回、排序质量与上下文开销）、切片感知诊断聚合、任务级门禁（成功任务不得丢失已确认证据）、任务结果记录，以及在等回放预算下比较确定性/模型提案器且只写审计事件的外层循环；可选模型仅做候选选择/解释，属于工程评测闭环，不声称论文实验结果或 coding 成功率 |

| 文件 | 对应论文 |
|---|---|
| `src/dmsa/gradient/samples.py` | §5.1 GradientSample 数据结构 |
| `src/dmsa/gradient/embedding.py` | §5.2 嵌入编码（v1 用哈希 fallback，v2 用 sentence-transformer） |
| `src/dmsa/gradient/llm.py` | §5.2 真实嵌入（OpenAIEmbedder）+ §5.4 真实 LLM 融合（LLMFusion，可选依赖 openai） |
| `src/dmsa/gradient/clustering.py` | §5.3 HDBSCAN 密度聚类 + 单链接 fallback |
| `src/dmsa/gradient/fusion.py` | §5.4 LLM 融合（v1 StaticFusion / RuleBasedFusion，v2 接真实 LLM） |
| `src/dmsa/gradient/routing.py` | §5.5 冲突检测 + 条件分支生成 |
| `src/dmsa/gradient/aggregator.py` | §5.6 SGAAggregator 完整流程 |

### L3 Tool-Use 反向传播（论文 §6）

| 文件 | 对应论文 |
|---|---|
| `src/dmsa/toolbp/schema_node.py` | §6.1 ToolSchemaNode 设计 |
| `src/dmsa/toolbp/ast_projection.py` | §6.2 JSON Schema ↔ AST 投影 |
| `src/dmsa/toolbp/edit_ops.py` | §6.3 编辑指令类型 (UPDATE_LEAF / UPDATE_REQUIRED) |
| `src/dmsa/toolbp/critic.py` | §6.4 工具调用结果 → FeedbackSignal 启发式 |
| `src/dmsa/toolbp/projector.py` | §6.5 ToolBPEngine 编排 + AST 投影 + schema 校验 |

### L4 MCP Server（论文 §7 系统集成）

| 文件 | 对应论文 |
|---|---|
| `src/dmsa/mcp_server/protocol.py` | §7.1 MCP 协议 |
| `src/dmsa/mcp_server/server.py` | §7.2 server 主体 |
| `src/dmsa/mcp_server/tools.py` | §7.3 7 个工具定义 |
| `src/dmsa/mcp_server/handlers/*.py` | §7.4 工具实现 |
| `src/dmsa/mcp_server/cli.py` | §7.5 dmsa-mcp-server CLI 入口 |

## 实验数据来源

MemoryLayer 生命周期过滤的实现说明见
[active-memory-retrieval](algorithms/active-memory-retrieval.md)。它保留 PMD 原有评分，
仅在候选和 lineage 扩展结果进入排序前剔除非 ACTIVE/已过期节点，不改变论文算法结论。

论文中的所有 benchmark 数据都可通过 `dmsa` 公共 API 复现：

```python
# 写入测试记忆
layer.add_memory(content=..., prompt_context=ctx, importance=0.8)

# 反馈
samples = [make_sample(feedback_text=...) for _ in range(N)]
result = SGAAggregator().aggregate(samples)
```

详见 `examples/` 目录的 6 个可运行示例。


## 可证伪的工程假设与对照

比较相同历史中的两种修法时，优先交付同一测试在两组历史中截然不同的真实结果。代码在 `memory/kernel/selector.py`；学习权重的准入证据来自独立测试和分仓配对，而非上线后的自我反馈。论文级主张需要在多仓留出集上与等预算普通排序、人工挑选、同源非判别证据分别比较。当前小型闭环只能检验机制。[算法与复现](algorithms/diagnostic-evidence.md)

同条件比较的工程假设现在有三个可单独关闭的部件：具名检查、带出处的条件观测和固定预算的字段覆盖。公开题实验固定同一个解题模型，在相同的父提交上独立运行上游测试，并用按仓库留出的任务验收。逐题记录支持对“召回了判别证据”和“因此修好了代码”分别检验。[复现实验](../benchmarks/coding/README.md)

本轮 16 道公开留出 Bug 中，完整 DMSA 在 15 道上调用判别，在 2 道上改变解题器所见证据，最终测试通过数与固定排序相同。两道都依赖具名检查；输入历史没有被本版提取器识别出的条件观测行。该结果验证了真实请求中的触发与交付，跨仓解题收益仍待证明。[逐题记录](../benchmarks/results/public-code-cycle2.json)

### 源码补读的独立对照

这轮检验一个更窄的假设：同一题、同一段历史、同样长的源码窗口，历史能否把解题器带到更有用的当前代码。先冻结读点，再分别观察是否覆盖上游改动、模型是否在新展示的行中实际编辑、独立测试是否通过。另设按题目读代码且不给历史的对照。读点改变但通过数持平，可将“影响了定位”与“提高了修复成功率”区分开。历史输入、模型、分组与上轮相同，跨方法比较只在本轮等预算的三组内进行。[实验设计](../benchmarks/coding/README.md)

32 道留出旧题、两个噪声档共 64 次。固定历史文字后，按问题选读点与按问题加历史选读点分别覆盖 36 与 37 次上游改动位置，两组逐题通过情况完全一致。当前证据支持定位覆盖的改善，尚未证明跨任务修复率提高。[等预算逐题结果](../benchmarks/results/public-source-read.json)

### 有出处的跨文件证据与发布保护

本轮将两个可证伪的命题分开测量。第一，否定和撤回能否阻止误提升，可直接用 Add/Search 的反例以及撤回前的版本检验。第二，在等长的历史窗口和源码窗口里，真实的第二个修改位置能否多修好题。分别报告“链是否有第二段”“一次等预算纠错有没有产出可应用的补丁”“上游测试是否通过”。新仓上的对照和从历史祖先实测调用栈的补充实验单独计数。加噪 Feature 单独保护。[实验入口](../benchmarks/coding/chain_trials.py)

### 固定历史文字与源码位置的交叉对照

先按同一父版本的多个文件核对“有几个文件、能证明几条调用、模型能看见几条调用”，随后冻结过去确有成功和失败的题。实验分别固定源码位置更换历史，固定历史更换源码，再对同一个解题器单独开启两种判别器。统计触发、产生带出处的证据、改变实际交付、独立测试翻转四个环节。首稿完整、最终 JSON 完整、补丁可应用和测试通过分别计数。旧题用于归因，发布仍需独立验证。[跨文件审计](../benchmarks/results/public-diff-stages.json) · [逐题对照](../benchmarks/results/public-frozen-ablation.json)

### 历史静态边与旧测试的迁移实验

将“Git 中存在的直接调用”“限额内写入”“被 Search 引用”和“到达模型窗口”逐级计数。另对从未参加此前模型评测的两个仓库，固定同一祖先的历史工具结果，比较按题面补读与按旧测试定义补读。真实调用、测试交付、修复是否通过各有独立回执。[源码审计](../benchmarks/results/public-source-witness.json) · [新仓逐题结果](../benchmarks/results/public-test-history-transfer.json)

### 用真实执行检验历史测试的定位价值

在已知漏定位的四题上，先冻结模型能看到的历史和当前源码，再检验旧测试执行过的行、已展示调用处和未展示实现。四题共 19 段上游改动，可编辑窗口与其相交的段数从 3 增至 6，新增的三段都属于同一道题。两种输出分配下，目标测试通过数均为零。这支持继续研究测试到实现的定位机制。要验证其对修题的贡献，还需要在新题上观察成败翻转。[分两稿的逐题回执](../benchmarks/results/public-execution-read.json) · [单稿的逐题回执](../benchmarks/results/public-execution-read-512.json)

### 操作、对象和补丁行为分开评测

以同一个历史测试的真实调用绑定复制方式与实参类型，并在父版本检查当前测试执行时能否复现这项观测。独立开关测试选择和编辑范围。四道开发题上，两项一起开启后，能编译且有实际源码改动的回答由 3/8 变为 6/8，目标测试通过数均为零，已有测试抽查从 8/8 变为 7/8。此结果支持区分定位、编辑有效性与行为正确性。闭源榜收益仍需独立验收。[逐题回执](../benchmarks/results/public-operation-edit.json)

### 用跨版本观测检验“改了代码，行为也恢复了吗”

研究假设是旧版本在特定输入上的输出能帮助解题器区分两个修复解释。当前实现将这项假设分成证据交付、补丁筛查、最终解题三项。四道已知开发题中，一道从修复前的历史获得了可复现的行为差异。初试仅给回调次数的组救回一次，补丁通过目标测试和 25 项父版测试；改用显式版本标签和输入示例后，各组通过数均为 0/8。候选检查在触发的两次作答中都挡住了错误首稿。现有数据支持筛查能力。题型覆盖、独立仓库的净收益与含噪历史的稳定性仍待检验。[正式回放](../benchmarks/results/public-behavior-replay.json) · [探索性试跑](../benchmarks/results/public-behavior-arrow-pilot.json)

### 在相同上下文中分别移除行为与位置

本轮把同一条行为记忆拆成位置、行为、共同交付和空白四组。发送者故障的三项实证是历史确有可重放差异，模型窗口确有行为和位置，模型仍生成两侧等价的条件语句。新仓 sortedcontainers 有十条可提取的复制预期，bidict 的真实故障在给定的修复前历史中没有触发这些规则。现有数据适合报告证据交付和识别方向的边界；独立样本的解题净增仍待验证。[开发题对照](../benchmarks/results/public-behavior-factorial.json) · [新仓对照](../benchmarks/results/public-contract-transfer.json)

### 用历史行为在两种局部改法间作选择

固定四道开发 Bug 的源码、首稿输入、历史证据和输出预算后，四组结果依次为 0/8（直接提交）、0/8（历史检查）、0/8（历史检查并解释两支相同）、2/8（历史检查两种局部改法）。两个通过来自同一道 blinker 题的两次回放。独立裁判和 25 项旧测试均通过。这里能归因于增加了候选与行为重放；跨故障泛化、单靠服务端交付记忆带来的增益和闭源榜收益仍待独立样本验证。[开发题逐条结果](../benchmarks/results/public-branch-repair.json)

bidict 的旧材料中，交换操作数的两个表达式出现在同一段测试说明里。普通 `/add` 和 `/search` 交付了原文，引用的父版测试六组参数均通过。判分后独立使用父版样本分别测量两种直接比较、两种字典查找，四个实测值另列在结果中。输出预算消融使用同一个上游裁判。[bidict 的来源、测量和补丁](../benchmarks/results/public-ordered-equality.json)

### 把“到过这个文件”和“看到修改位置”分别计分

在已用于开发的 bidict 故障上，先固定旧版 Search 引文和输出上限，再分别改变补读内容、补丁格式。经历史参数执行确认的第二个实现能找回正确文件，但只读方法入口或辅助方法，仍只覆盖 5 个上游改动区间中的 2 个。用调用的参数差异选择互斥分支，覆盖增至 4 个。位置来自父版，改动区间在模型回答后才用于计分。后一种读法是本轮在观察入口方案后增加的探索组。

16 次作答只涉及 1 道题，全部未通过独立目标测试。两次可应用补丁均来自分支补读加行区间编辑；其中一份带坏了原先通过的两个参数用例。结果支持报告局部可见性提升，独立任务上的修复净增仍待验证。[源码窗口、补丁与逐用例对照](../benchmarks/results/public-dispatch-read.json)

### 检查一项旧行为能否区分两份补丁

在同一道已知的 bidict 开发题上冻结两份原始回答，保持解题器输入和实际补丁一致。先在父版组合 100 个场景，每个场景测成功和回滚，得到 650 项相互关联的检查。只观察可见内容、键序时，两份草稿都保住了这些检查。加入旧有顺序索引的键后，第二份丢掉 6 项。固定配方后校准，上游修复保住全部 602 项原通过检查，还修复了父版的 48 项失败。

被拦草稿在独立的上游目标用例中带坏 2 项。两份草稿均通过所选的 54 个旧测试。此轮证据支持在这道已研究的题上区分退步、持平和改善；配方开发看过旧草稿的回放结果，跨项目净收益还需要新题验证。[逐项结果与回执](../benchmarks/results/public-rollback-guard.json)

### 等长提示下，失败样例有没有救回真实题

在此前几轮未使用的 toolz 仓库，用两道真实提交比较一次首稿和一次纠错。两题均用第十二轮的 4B 模型及权重指纹。由公开题名定位同名函数，正常 HTTP Add/Search 提供修复前的断言和实测回执。实验专门注册了两个函数的参考行为。独立裁判在回答冻结后才读取上游目标测试，另对照整个父版相关测试文件。

`interpose` 首稿通过。另一题 `accumulate` 的行区间第二稿均在 256 输出 token 内截断。看到截断后增加的单语句实验中，两份补丁均可运行，普通提示通过 10/28 项探针，加入失败样例通过 24/28 项，两份均未通过独立裁判。整题净救回为 0。该仓库现在属于开发样本，探索性读法在新的独立仓库复验前不能用于 RSI 发布。[成对判分与原始修改](../benchmarks/results/public-sequence-retry.json)

同一道 toolz 开发题中，把失败样例和旧断言同时交给第二稿。三组在同一首稿、源码、语句编辑方式和 959 个实际输入 token 下，历史检查分别通过 10、24 和 10 项，独立目标测试均失败。证据确实到达模型，但对整题没有净增。[三组真实补丁](../benchmarks/results/public-preservation-retry.json)

- `memory/coding/applicability.py` 将历史适用条件与工具验证放在证据交付前检查，
  对应 DMSA 中可追溯的证据选择。当前为显式启用的实验策略。

在同一道已知的 toolz `accumulate` 故障中，固定同一份可运行草稿和源码，普通反馈、历史断言、真实回归反馈三组第二稿各 821 输入 token，均未通过独立目标测试。额外的局部语法树候选保留旧比较并处理迭代耗尽，通过 28 项探针及独立目标测试，旧用例无新增失败。本轮测量的是开发题上可重放的修复机制。[逐项结果](../benchmarks/results/public-regression-retry.json)

### OCR 词框匹配与裁图

ASCII 词框在查询中匹配完整标识符，避免单字母词误命中普通英文单词；中文词框允许贴邻中文查询。仅唯一词框且裁图字节更小时返回裁图。此规则是工程实现，不声称为论文贡献。Windows OCR 试验仅在回放注入真实识别词框，生产路径优先 Tesseract，Windows 可安装可选依赖以启用系统 OCR 回退。[实验结果](../benchmarks/results/visual-windows-ocr-fixed.json)

### 生成可复现性与模型指纹（2026-12-06）

本地评测模型 `dmsa-eval-qwen3:4b` 的内容指纹在 2026-12-05 23:45 由 `c6eae078…` 变为
`cf3a8117…`。用历史回答缓存逐 token 还原 prompt（`encode(decode(context[:prompt_eval_count]))`
与原 token 序列一致）后重复生成：同一 prompt 连续 5 次有 2 个不同回答，首个回答与后续回答不同；
在每次生成前插入一条填满上下文、首 token 不同的请求挤掉前缀缓存后，3 个 prompt 各 3–4 次生成
全部逐字一致，但只有 1 个 prompt 复现了历史回答。结论是：历史单次运行的配对数字带有未知的
运行间方差，新实验必须在同一模型、同一 flush 策略下自建基线，不得与历史数字混用。
[基线变体](../benchmarks/results/generation-determinism-1206.json) ·
[冷启动变体](../benchmarks/results/generation-determinism-1206-coldflush.json) ·
[深冷启动变体](../benchmarks/results/generation-determinism-1206-deepflush.json)

### 字段级归因的绑定强度与代价（2026-12-06）

把验证行与补丁的绑定从「只认文件名对应」放宽为「强绑定优先、唯一候选时才按包范围回退」后，
在原有 10 个反例上绑定正确率由 0.857 升到 0.875、ground truth 覆盖率由 0.6 升到 0.7
（`ce6_stem_mismatch_click_style` 从 0 张卡变为 1 张正确卡）。在追加的 3 个反例上（扁平布局无关
测试、包内无关测试、同包两处待测修改）覆盖率由 0.545 升到 0.636，绑定正确率由 0.857 降到
0.778：包内无关测试会被错绑 1 次，同包两处修改因回退强度相同而仍然无法区分。这条规则是工程
修正，不构成论文已验证的创新点。
[放宽后 10 例](../benchmarks/results/attribution-audit-1206-relaxed.json) ·
[严格口径 13 例](../benchmarks/results/attribution-audit-1206-strict-extended.json) ·
[放宽口径 13 例](../benchmarks/results/attribution-audit-1206-relaxed-extended.json)

同一改动还改变了写入路径产出的检索证据：放宽档多绑出验证事件，经验卡与 `[anchors]` 行随之变化。
在 28 题冻结语料上同输入重放两档（严格档用只认文件名的 `match_rank` 补丁实现），严格档 28/28 逐字
复现历史 `visible_hash`，放宽档只有 18/28；原始证据 13/28 变化、256 token 可见窗口 10/28 变化、
token 总量 +2831。因此任何以「证据逐字复现历史」为前提的历史数字在放宽档下都不再成立，需要重跑
才能与当前代码对齐；严格档重放与放宽档落地前缓存的原始证据 8/8 逐字一致。这同样属于工程口径的
代价，不构成论文已验证的创新点。
[两档对照](../benchmarks/results/evidence-relaxation-impact-1206.json)

同一改动写入端重跑判别器诊断：原先 24 次触发里有 6 次因 `no_cards`（click 按功能分文件，
整个 scope 的卡数为 0）被拦下，现在 24 次全部到达配对门。判别器产出一条笔记的条件是：同一个
`(check, phase)` 组里存在两个不同补丁且判定不同。按这个条件对三份诊断做机器统计
（`benchmarks/coding/contrast_availability.py`，并按 `trace_selector` 的判定式独立重算接受与拒绝
计数，三份都与文件记录逐项一致）：历史快照 reader 下 96 个组里有 12 个组确实带两个不同补丁
（全部在 more-itertools），但**没有任何一个组出现两种判定**（`groups_two_states=0`）；当前 reader 把
check 粒度从类级改成方法级后，这 12 个双补丁组被拆成单卡组，108 与 150 个组里带两个补丁的组数
都是 0。三份诊断的 `groups_contrast_available` 与 `n_accepted_pairs` 都是 0。因此零产出的原因是
语料里不存在「同一 check 在两个补丁下判定相反」的样本，不是门限或算法；算法在有相反对样本时能
产出（`tests/test_diagnostic_selector.py::test_opposite_observations_have_priority_only_for_bug_queries`
用合成历史证明）。保持 `diagnostic_weight` 默认关闭是正确处置。
[相反对可用性统计](../benchmarks/results/contrast-availability-1206.json) ·
[放宽后逐门诊断](../benchmarks/results/diagnostic-zero-output-1206-relaxed.json) ·
[当前代码复跑](../benchmarks/results/diagnostic-zero-output-1206-current.json)
