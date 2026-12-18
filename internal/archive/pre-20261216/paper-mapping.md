# Paper Mapping — 论文对应关系

**2026-12-15 · M4 工程验证**　[02 库内补查](algorithms/1214-recheck.md)、[03 完整组](algorithms/1214-sets.md)、[04 原件定位](algorithms/1214-span.md) 共用 [05 的读取约束](algorithms/1214-state.md)，并沿用 01 的条件更新。检验对象是一次 Add/Search 实际交付的证据、适用条件和预算。已见题与内部夹具分开记录，不能据此推断新题泛化或外部任务成功率。见[集成对照与局限](note/1214创新方向/plan-1215/m4-coordination.md)。下文各阶段数字按原日期保留。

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
结构事实显式化，不构成论文已验证的创新点，也不声称 coding 成功率提升。其中关系扩展由
`SearchPolicy.relation_window` 启用，默认 `0`，需手动开启。
`coding.ids.scope_key` 的仓库维度分区（`user#repo`）同样是工程隔离手段，用于让不同仓库的
证据、语料指纹与回放样本互不干扰，不对应论文创新点。
同层的 `coding.tokenize` 与 `coding.storage_queries` 稀疏通道（trigram 分词 + 标识符片段拆分 + 短词 LIKE 兜底）
是可检索性工程修正，同样不对应论文创新点，只影响召回通道的实现细节。
`coding.ranking` 的证据质量先验（目标路径补丁、已验证代码、失败尝试与过期写入降权）也是工程排序
修正，不声称论文实验结果或 coding 成功率；其效果只能由代理噪声基准和真实 Coding Agent 配对任务测量。

同层新增的一组工程能力——写入门控与遗忘淘汰（`coding.admission` / `coding.governance` /
`coding.trust` / `coding.trust_store`；信任度进一步归类为条目状态，进入冲突处理、合并、
淘汰与装包，配对回放见 `benchmarks/coding/trust_replay.py`，`trust_weight` 默认仍为 `0.02`）、
条目级因果归因与端到端有效性度量
（`gradient.attribution` / `gradient.effectiveness`）、程序性记忆（`coding.procedures` /
`coding.procedure_store` / `coding.procedure_service`）、团队作用域与写冲突仲裁
（`coding.teams` / `coding.team_service`）、多跳迭代检索与召回解释
（`coding.multihop` / `coding.recall_service` / `coding.explanation`）、记忆合并与跨仓库迁移
（`coding.generalize` / `coding.consolidation_*`）、稠密混合检索与有界重排
（`coding.hybrid` / `coding.hybrid_service`；稠密 ANN 与精确扫描的同题对照与各规模查询
P95 曲线见 `benchmarks/coding/ann_vs_exact.py`，合成语料、`official_score` 为 null，
2026-12-08 服务端曲线补齐 1M 档：ANN P95 43.8ms 但该档 R@5=0.0，探针实证为
近重复噪声簇下 HNSW 图可达性失效（同过滤 exact=True 检索金标 R@5=1.0、数据完好），
不外推为生产容量结论、不声称提升；
同名异义 / 过时版本 / 相反条件三类针对性干扰的误导记忆率与最差噪声切片见
`benchmarks/coding/targeted_noise.py`，同为合成语料、`official_score` 为 null）
以及时序 as-of 查询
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
  对应 DMSA 中可追溯的证据选择。当前为显式启用的实验策略（`SearchPolicy.applicability` 默认 `0`，需手动开启）。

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

### Ollama 模板丢弃 system 指令的溯源（2026-12-07）

`/api/show` 显示 `dmsa-eval-qwen3:4b` 的 template 仅 13 字符（`{{ .Prompt }}`），
不引用 `.System` 或 `.Messages`。因此该模型此前通过 chat role 发送的默认
UNKNOWN、强制作答和无证据先验 system 均未进入上下文；相同证据上的输出也
几乎一致。相关 4B 历史数字只能作为“无 system 指令”的生成结果，不能用于
声称模型不会遵循 UNKNOWN 或强制作答提示。新的 `embed_system_in_prompt=true`
把指令前置到 user 文本，并记录 system 哈希；embedded 默认/严格/强制控制臂
与旧结果分开比较。`send_system_role=false` 可进一步得到 user-only 条件，避免
正常模板把嵌入指令与 system role 各发送一次；报告分别记录
`embedded_plus_chat_role` 与 `embedded_user_only`。标准 `qwen3:4b`、8B、14B、
32B 模板会渲染 system，但权重或量化差异仍需按各自 spec 解释。
[模板溯源](../benchmarks/results/vertical-ollama-template-provenance.json) ·
[embedded 控制报告](../benchmarks/results/vertical-model-4b-embedded-controls-rules-v41.json)

### 弃答门的精确阈值前沿与 oracle 边界（2026-12-07）

在同一批已保存回答上枚举全部观测到的 top-1 分数边界后，sparse 要让 147 个
gold-miss 全部不再作答，必须弃答全部 500 题，e2e 从 0.216 降为 0；Qwen hybrid
要让 29 个 miss 全部不再作答，需弃答 429/500，e2e 从 0.286 降为 0.056。
这是使用正确性标签的事后诊断，不是可部署阈值选择。`oracle_all_miss` 只知道
gold-session 是否命中；`oracle_wrong_on_miss_only` 还知道哪个答案 substring
错误，后者甚至保留未命中的蒙对答案，二者都不是检索相关性信号，也不能把
substring 错误代理称为人工编造率。
[sparse 前沿](../benchmarks/results/vertical-gate-frontier-sparse.json) ·
[Qwen hybrid 前沿](../benchmarks/results/vertical-gate-frontier-qwen-hybrid.json)

### 检索门与模型 UNKNOWN 的组合（2026-12-07）

在 500 题同一 Qwen hybrid 冻结证据上，将先验覆盖度门（0.5）、无标签 top-1
中位数门（0.042175）与模型首行 UNKNOWN 做 OR/AND 反事实组合。覆盖度 OR
UNKNOWN 在 4B/8B/14B/32B 上分别留下 14/9/8/11 个未命中实质作答，e2e 为
0.250/0.228/0.250/0.282；分数 OR UNKNOWN 留下 9/6/4/8 个，e2e 降为
0.162/0.150/0.160/0.184。AND 基本保持原 e2e，但新增拦截很少；信号重叠单独
记录，不能把 AND 当作两个独立检测器的收益相加。空 raw、UNKNOWN 与实质作答
分开计数，未命中 substring 错误仍只是缺乏支持的代理，不是人工编造率。
sparse strict-embedded 再加覆盖度门可把 18 个未命中实质作答降到 6，e2e
仅 0.138→0.136、损失 1 个正确 hit 答案；全 OR 可降到 0，但 e2e=0.072、
损失 33 个正确 hit 答案。sparse 与 Qwen hybrid 的证据和提示不同，不合并计数。
[Qwen 组合门](../benchmarks/results/vertical-gate-combination-qwen-hybrid-500.json) ·
[sparse 组合门](../benchmarks/results/vertical-gate-combination-sparse-500.json)

### 时间坐标焦点题型的多重比较校正（2026-12-07）

对目标 1 点名的时序推理（133 题）与知识更新（78 题）补齐日期单臂、序号、
日期+序号的 6 个 McNemar 检验，并在该预注册焦点族内做 BH-FDR 校正。原始
p 为 0.803619–1.0，BH-q 均为 1.0；序号臂 e2e 分别 0.1429→0.1504 与
0.3718→0.3974，只是小幅度点估计，不能宣称时间坐标有效。日期单臂在时序题
为 0.1429→0.1353，知识更新保持 0.3718。该校正只覆盖 6 个焦点比较，不代表
全报告所有探索性检验都已校正。
[焦点检验](../benchmarks/vertical/sequence_focus_tests.py) ·
[最终汇总](../benchmarks/results/vertical-final-summary.json)

### 偏好 judge 的全集覆盖门禁（2026-12-07）

`preference-human-v1` 已由用户确认，但确认口径不等于完成人工双标。除双人
一致率与 judge-共识一致率均须 ≥90% 外，两份标注还必须覆盖 judge 的全部
`case_id`：无缺失、额外或重复 ID，且无空白标签。少量已标样本的 100% 一致
只保留为 `human_agreement_on_labeled_subset` 诊断，顶层一致率置空，
`verified`/`calibrated` 不得为真。当前真实盲标仍为两侧 0/30。
[覆盖预检](../benchmarks/vertical/judge_annotation.py) ·
[评估产物](../benchmarks/results/vertical-judge-evaluation-v4-blind.json)

### 多模态三档对照的 OCR 降级标注与字段正确率分档（2026-12-08）

三档对照（OCR 文本 / 局部裁剪 / 原图回读）的图文基线从两张图扩到 8 张
确定性合成截图（4 值 × clean/degraded 两档），并引入两个标注量：
`ocr_degraded`（以「真值字段是否被识别」为置信度降级代理，Windows OCR
无置信度分数）与按渲染档汇总的 `field_accuracy`。真 WinRT OCR 实测两档
字段正确率均为 0.75，失败模式全同——词标 `TICKET` 被切分为 `T`/`℃`/`KET`，
与质量档无关；本合成降档未诱发额外字段损失，不声称任何提升或退化差异。
合成夹具仅证明降级标注与字段分档机制端到端可判别，不代表真实分布；
`official_score` 恒为 null。
[三档夹具与标注](../benchmarks/coding/visual_tiers.py) ·
[真 OCR 实测](../benchmarks/results/visual-windows-ocr-tiers-1208.json) ·
[mock 真值框基线](../benchmarks/results/visual-baseline-4values-1208.json)

### hybrid 默认检索配置与 single-session-preference 短板（2026-12-08）

hybrid 检索（sparse + dense 融合，Qwen3-Embedding-0.6B / TEI 1024d）在
LongMemEval-S 500 题配对对照中把 R@5 从 0.706（同库 `dense_weight=0` 消融）
提到 0.942、端到端问答从 0.216 提到 0.286（配对 McNemar p=0.000187），
据此固化为纵向赛道默认检索配置：`benchmarks.vertical.cli` 在配置
`--embedder tei|ollama` 时默认臂含 hybrid，无 embedder 时回退纯稀疏臂。
`single-session-preference` 是最弱题型（R@5 0.30 → 0.667，距最佳题型仍差
32pp），单独报告见 `benchmarks/vertical/shortboard.py`；该题型为偏好题，
substring e2e 恒为 0，以 preference 指标计分（prefer_hit_rate
0.1333 → 0.30，n=30）。全部为本地代理指标，`official_score` 为 null，
结论只覆盖本语料，不外推为论文实验结果。
[短板报告](../benchmarks/results/vertical-single-session-preference-shortboard-1208.json) ·
[检索层产物](../benchmarks/results/vertical-longmemeval-hybrid-qwen3-tei.json) ·
[问答产物](../benchmarks/results/vertical-qwen3-tei-hybrid-qa-4b-emb.json)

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

### 四层交付损失分解（2026-12-08）

把「检索召回高但端到端答不对」拆成候选 / 入选 / 交付 / 可见前缀四层，并输出四个互斥桶
（`benchmarks/vertical/delivery_loss.py`）。在 500 题冻结语料上，Qwen hybrid 把「gold 未入选」
从 sparse 的 138 压到 25，端到端从 0.216 升到 0.270，但主损失落在「入选了却没把答案交付给
Answer」这一层：200（sparse）/ 263（hybrid），占 40% / 52.6%。可见前缀层两套都基本不掉
（hybrid `prompt_fits_context_rate` 1.0，500/500 记录；sparse 无记录，如实给 `null`）。
结论是当前瓶颈在证据打包/交付层而非检索层，换 embedding 收益有限。交付判定用 gold 答案串
的字符串代理，会漏掉换说法、也会误命中同名串，不构成人工事实性审计；`official_score` 恒为
`null`。对 147 个 gold-miss 的逐条归因（`benchmarks/vertical/miss_attribution.py`）显示：
全部 147 题都仍作答，其中只有 9 题答案串其实在交付文本里却答错、4 题靠非 gold 会话蒙对，
134 题是没有任何答案串仍在作答——miss 侧主损失是「无证据仍作答」，不是「证据在场读错」。
[sparse 分解](../benchmarks/results/vertical-delivery-loss-sparse-1208.json) ·
[hybrid 分解](../benchmarks/results/vertical-delivery-loss-hybrid-1208.json)

### Oracle 等长对照的准入判据（2026-12-08）

第四臂（等长提示对照）要求对照文本与正例字符长度差 ≤5%，否则长度与内容混淆。
`benchmarks/coding/oracle_gate.py` 把这条判据做成可复现准入门禁，并按
`bug|feature × relevant|noisy` 逐切片拒绝超额声明。冻结标注绑定结果：16 项 / 13 项已标注 /
5 项等长可入 / 11 项被挡；`bug/relevant` 4 项标注 0 项等长，当前候选池给不出等长对照，
该切片上第四臂跑不了。这是实验设计约束的显式化，不是算法创新点。
[绑定结果](../benchmarks/results/oracle-gate-binding-1208.json)

### 写入门控的拒绝分布可见化（2026-12-08）

写入门控（novel / idempotent / empty_content / redundant / conflict_candidate）此前只把
判定原因随返回值丢给调用方就消失，治理不了「被拒绝了多少、各占多少」。现在每次判定记进
常驻计数器 `dmsa.write.admission.<reason>`，`benchmarks/coding/write_gate_report` 汇总成
各 reason 计数与占比、总拒绝率，未知 reason 单列。计数器是进程内累积的本地代理观测，不
是全量历史库统计，`official_score` 恒为 null；这是把既有门控判定显性化的工程改动，
不声称为论文贡献。在冻结合成清单 `mini.json` 上按固定写入形态（每条证据/噪声各一次 Add、
独立 session）回放：26 次判定全部 `novel`，`rejection_rate` 0.0——该清单里没有任何两条文本
过 0.95 相似阈值，因此它测不出拒绝分支，拒绝路径的正确性由单测覆盖。
[回放结果](../benchmarks/results/write-gate-distribution-1208.json)

### 8B 求解臂的输出协议瓶颈解除（2026-12-08）

在冻结析因子子集（8 项 × base / out768 两臂）上重跑 `qwen3:8b`：base 首次完整 7/8、
out768 8/8，`unscorable` 与 `incomplete_generation` 全为 0，4B 时代 50% 的 `malformed_json`
消失，失败模式转为 `applied 5 / unknown_file_or_range 2`（两臂一致），`baseline_pass` 仍为 0。
即 8B 解除了输出协议瓶颈、判分完全可判，剩余损失是求解能力而非格式。该结论只覆盖这个
冻结子集，不是全量 pass 声明；`official_score` 恒为 `null`。
[8B 重测](../benchmarks/results/budget-ablation-1208-8b.json)

### 事实层同键撤销与 re-promote（2026-12-08）

E2（`innovation-and-backlog-summary-1205.md`）把 TEPA 的「同键有效性替换」扩展到
`temporal_facts` 事实层：同键（subject+relation）无界新状态撤销冲突旧状态，原文保留、
`fact_history` 供审计、`repromote` 供纠错；撤销决定带 revision 不回溯，as-of 回看不受
影响。有界时间窗不参与撤销（保持「临时区间结束恢复长期事实」语义），同 revision 并列
矛盾仍保留出处。这是行为改动而非评测数字：文本事实查询从此不再在完全反转场景返回被
更新的旧值，但**其对文本赛道成绩的影响尚未重测**，不声称任何提升；`official_score` 恒为
null。实现与测试见 `src/dmsa/memory/adapters/fact_supersede.py`、
`tests/test_fact_supersede.py`（8 项：撤销/时间窗/计划迁移/re-promote/as-of 不回溯/乱序
回填/异常路径/同 revision 并列）。

### 判别证据来源扩展（2026-12-08）

B2（`innovation-and-backlog-summary-1205.md`）把「一行恰有一个 check + 单一 PASSED/FAILED」
的判别证据口径扩展为共享归一函数 `dmsa.memory.coding.extraction.line_verdict`，验证侧
（`adapters/verification.py`）、失败前观测标注（`coding/episodes.py`）与判别侧
（`kernel/selector.py`）、适用性过滤（`coding/applicability.py`）、历史链
（`kernel/history_chain.py`）三侧共用：`0 failed`/`0 errors` 剔除后不算失败、`0 passed`
不算通过、混合信号按失败计，新增退出码行（`exit code N`，非零即失败、零即通过）与断言
展开行（`actual=…` 即失败）两类判定来源，参数化用例 nodeid 的引号/括号收尾也纳入锚定。
这是判别器输入覆盖面的行为改动，**对判别产出与编码赛道成绩的影响未重测**（冻结语料里
`groups_two_states=0` 的结论不因此改变），不声称任何提升；`official_score` 恒为 null。
测试见 `tests/test_selector_verdict_sources.py`（4 项：归一化/退出码与断言/参数化锚定/
端到端判别）。

### 判定口径更正：成对相等的观测行是通过（2026-12-13）

上节把任何带 `actual=…` 的行按断言展开判为失败，但条件观测行
（`metric=… expected=… actual=… <cond>=…`）同样带 `actual=`：实测值与期望值相等时它是一条
**通过观测**，此前却被判为失败。后果是「修复 + 验证通过 + 带条件的通过观测」在同一消息里
产生一个通过事件和一个虚假的失败事件，刚建的经验卡被同条件的失败判定当场关闭——条件分支
机制（`episode_versions.cond`）对机器可读观测等于不生效；既有测试用的是口述条件
（「单租户价格正确」），没有覆盖这条路径。`line_verdict` 现在对 `actual` 与 `expected`
成对出现的行按二者是否相等判定：相等是通过，不等才是失败；行内另有失败信号（`FAILED`、
否定通过、非零退出码）时仍按失败计；只带 `actual=` 的断言展开行维持失败。三侧共用方
（验证、判别、适用性、历史链）同步受影响：带成对相等观测的具名检查行现在计入通过。
这是判定口径的行为改动，**对检索与编码赛道成绩的影响未重测**，不声称任何提升；
`official_score` 恒为 null。测试见 `tests/test_selector_verdict_sources.py`（新增 2 项：
成对相等通过 / 其它失败信号优先）与 `tests/test_conditional_branch.py`（模块条件分支、
撤销后重试两组正反对照）。

### 派生条目跟随来源状态（2026-12-13）

合并与迁移此前只在写入时剔除被淘汰与已争议的来源；来源在派生条目写入之后才失效时，
派生规则（包括迁到别的仓库的那一份）照常进入检索——一条已失效的经验借派生条目重新出现。
检索排序阶段现在补同一道检查（`src/dmsa/memory/coding/derived_support.py`）：一条派生条目
的来源**全部**被淘汰或判为争议时，与被淘汰条目同样对待；仍有一条来源可用则照常排序；
非派生条目不受影响。来源与派生条目可能不在同一作用域（迁移），按来源所在作用域读取状态；
状态取当前值，与淘汰标记本身一样不随时序坐标回看（淘汰标记的这一限制尚未修，见
`docs/OPEN_ISSUES.md` §6.1）。这是检索可见性的行为改动，**对检索指标的影响未重测**。
测试见 `tests/test_derived_support.py`（7 项：全量淘汰退出检索 / 部分可用保留 / 恢复后
回来 / 无关淘汰不牵连 / 争议同等对待 / 同作用域合并条目 / 单元）。

### 三处实验缺陷修复（2026-12-13 goal 批）

研究议程（`AGENT_MEMORY_RESEARCH_AGENDA_2026-12-13.md` §1）点名的三个实验风险全部
复现并修复，都属于「会让对照实验报假结论」的测量缺陷：

1. **交付计划依赖输入顺序**：`plan_delivery` 先按正文摘要去重再看条件，同一修法、
   条件各不相同的卡互相顶掉 —— 三张平台卡换序，正确平台的卡只在 18 种组合中的
   6 种入选最小集（议程附录脚本，修复前 `False 6/18`）。改为先按条件对齐分桶、
   桶内去重后，两种口径均为 `18/18`。
2. **自动组拿回已否定的经验**：四臂供给的 B 臂在最小集为空时回退池首项 —— 只含
   已反驳卡的池，计划抑制了它、供给却返回其正文；B 臂也未传任务条件。改为与
   `solver_delivery` 共用 `plan_delivery` 决策入口、任务条件显式传入、空供给合法
   不回退。
3. **等长对照泄漏与功劳台账错记**：D 臂只排检查节点，把 C 的说明行（含修法本身）
   搬进 D 后用换行补齐凑等长，自带样例 C/D 等长且 D 含修法、校验通过 —— 这样的
   D 只能检验「多给测试名是否有益」；`solver_delivery` 的台账按内容前 64 字符
   前缀归因，共用前缀的两条证据里被抑制的那条也被记成已送达。现在 D 臂要求
   调用方显式给出区分性内容（检查节点 + 修法要点行），凑不出等长如实交短文本，
   `contrast_validity` 校验字符与 token 同时等长、未提供清单记
   `unverified_contrast`；台账按实际渲染区间记账，被截掉的不计为送达。

修复不改变任何检索默认值与门禁；条件化交付规则版仍默认不接入主路径。**本轮只用
确定性反例与单元测试验证，未发起模型运行**；对预试验结论的影响待 P1-A 实测。
测试见 `tests/test_conditional_delivery.py`（顺序无关 18/18）、`tests/test_supply_arms.py`
（空供给 / 区分性内容 / token 等长）、`tests/test_solver_delivery.py`（渲染区间记账）。

### 12 题机制预试验（2026-12-13 goal 批）

选题一（经验可用性）与选题三（主动核验）的可行性预试验。**本节全部是本地代理指标，
`official_score` 恒为 null。12 道开发题只用来判断实验做得成做不成：不做显著性主张，
也不构成「记忆提升解题成功率」的证据。**

**装置**。题目在结果产生之前冻结（`mechanism-pilot-plan-1213.json`：4 仓 12 道开发题，
bug 6 / feature 6，21 道留出候选被登记表排除）。记忆侧材料是各题截止点之前祖先提交的
真实复测对（`history_receipts`：37 个历史回合里 14 个有「修改前失败、修改后通过」的
相反对，48 次真实 pytest 检查；没有回执的回合不产生经验卡）。同一份检索命中按四组交给
同一个解题器——无记忆、原文朴素拼接、条件交付规则版、主动核验版——每题每臂一次
256 token 首轮求解，纠错重试另计。入口在花预算之前核对「回执清单的题 = 冻结计划的题」
与「重算的证据摘要 = 准备阶段落盘的摘要」，对不上就拒绝运行。

**花预算之前的读数**（全部确定性；`pilot-prepare-1213d.json`、
`eval-precheck-pilot-1213d.json`）：

- **规则版与原文拼接在 12/12 题上可见正文逐字相同**（`rules_vs_raw=0`）。256 token 的
  证据窗口只装得下头一两条命中的开头，规则版的差别（最小集选择、去重、已否定证据抑制）
  都落在窗口之外。研究议程的第一条反证——「只做字段规范化和去重能否得到相同收益」——
  在这个窗口下**无从产生差别**；这不是「两者一样好」，要测规则版得先放大证据窗口。
- **主动核验的结论全部是「已修好」**：做核验的四种策略各选中 14 条检查，在截止点检出上
  全部通过，没有一条「历史失败复现」。这是材料决定的：经验卡只从成功的修复产生，卡的
  修复提交又在截止点之前，卡所指的检查在截止点代码上必然已经通过。**在这种材料上主动
  核验没有判别力**；它要起作用，得换材料——失败尝试卡、被后续改动破坏的修复、环境
  条件不同的验证。
- 2/12 题检索不到任何记忆；这两题的三个带记忆臂交的是纯占位填充，与无记忆臂只差
  「有没有填充」。
- 开关可触发数：relation_window 12、applicability 12、history_chain 9、
  verification_weight 6、slot_packing 2；observation_weight 与 lineage_window 为 0。
- 自检 `ok_to_spend_budget=true`：5 项适用检查全过（预算契约、登记表 `development`
  口径、截止点可见性 37/37、对照成立、可触发先验）；另 4 项要跑完才有输入。

**基线实测**（`mechanism-pilot-1213-baseline.json`，12 次首轮生成 + 9 次重试）：无记忆
解对 1/12（blinker d06b241，旧测试保护 `protected`）；补丁能应用 4/12，其中 3 个目标
测试未过；其余 8 题首轮输出在 256 token 处被截断（`malformed_json`），纠错重试后仍然
截断。四条停机条件均未触发。

**四组实测**（`mechanism-pilot-1213.json`，48 行 = 12 题 × 4 臂；首轮生成 32/48，
`rules` 全部 12 行命中缓存——提示与 `raw` 逐字相同；`official_score` 恒为 null）：

| 臂 | 解对 | 补丁可用 | 救回 | 带坏 | 净救回 | 判分环境异常 |
|---|---|---|---|---|---|---|
| 无记忆 | 1/12 | 4 | — | — | — | 0 |
| `raw` 原文拼接 | 0/12 | 7 | 0 | 1 | **−1** | 1 |
| `rules` 规则版 | 0/12 | 7 | 0 | 1 | **−1** | 0 |
| `verify_active` 主动核验 | 0/12 | 5 | 0 | 1 | **−1** | 0 |

- **没有一个带记忆的臂解对任何题**，而且三个臂都把基线唯一解对的那题（blinker d06b241）
  带坏了——但基线只有这 1 题解对，**带坏率 1.0 的分母是 1**，这一个数字没有普遍性；
  预试验的结论只能是「实验能跑通、读数能落地」，不是任何关于记忆价值的估计。
- 主失败模式仍是**输出截断**：四个臂的 `malformed_json`（256 token 输出写不完编辑 JSON）
  占未应用行的多数；带记忆臂的补丁可用率（7/12）高于无记忆（4/12），但也仅此而已。
- 功劳台账（最远阶段计数）：`raw` 42 条进提示、`rules` 30 条（最小集丢弃 12 条）、
  `verify_active` 17 条进提示 + 13 次检查执行、0 条走到「通过」——没有任何一行因为
  记忆而通过目标测试。
- 三条关键反证的回答：①「只做去重能否得到相同收益」——本轮读数是「无从产生差别」
  （可见正文逐字相同），不是「两者等价」；②「总核验是否更好」——只跑了 1 个核验臂，
  策略间对照如实记「不可估计」；③「降误用是否只靠一律拒用」——核验臂没有抑制任何
  记忆仍然带坏，且分母为 1，这个问题本轮没有可估计的答案。
- 一行判分环境异常（`raw` × blinker c4579f8，pytest 收集失败）如实记 `unscorable`
  单列，不当成「没解对」也不当成通过；同一补丁在另两臂各判一次均正常。

**位置补读的供给侧实测**（`localization-pilot-1213.json`，选题二 / P0-E，不调模型）。
同一批 12 题、同一份规则版证据、同一版检出，问的是「256 token 的补读额度怎么花，能让
可编辑范围多够到多少参考修复」：

| 补读方式 | 参考修复完整可表达的题 | 够得着的编辑目标 hunk（共 79） | 命中修复行的题 |
|---|---|---|---|
| 基线面（只编辑已展示行） | 2/12 | 29 | — |
| 题面词汇 | 2/12 | 36 | 3 |
| 相似历史所指位置 | 2/12 | 29 | 0 |
| 候选解释的分歧处 | 2/12 | 31 | 2 |
| 只给旧修法文本（不读源码） | 2/12 | 29 | — |
| `gold_position`（上限诊断） | 3/12 | 43 | 7 |

- 四种补读花法**没有一种让任何一道题从「不可表达」变成「可表达」**；相似历史所指的
  位置一次都没落在当前题的修复行上——历史指向的是别的函数。
- 位置给对也不够：`gold_position` 的位置由程序从参考修复推出（所在最内层函数或类，
  **不是人工标注**），10 题有补读、7 题命中，但只多救回 1 道题。卡在两处：每题最多
  补读 2 段（一道题的参考修复常散在 5–7 个函数里），以及定位器从作用域内**与题面词项
  相交的未展示行**起读、向两侧扩展到预算为止，窗口够不着离命中点很远的修复行。
- 「参考修复可表达」只是诊断，不是解题上限：基线解对的 blinker d06b241，它的参考修复
  在基线面上本来就不可表达（3 个 hunk 里 1 个够得着）——模型走了另一条路。
- 无关编辑量与耗时没有量（前者要知道模型实际改了哪些行，后者没有计时）。

**地板的两个来源要分开看**。基线 8/12 的失败是 256 token **输出**写不完编辑 JSON；
可表达性说的是**输入**面够不够得着参考修复。位置补读解决不了前者，在当前额度下也抬不动
后者。

**成对改判题**（选题四 / P2-A，`mind-change-pairs-1213.json`）：不变性 3 对、必要条件
有效期 1 对、撤销后再支持 1 对、迟到补录 1 对，6/6 构造成功，19 项检查全过；来源换序后
输出逐字不变。「决定」由探针读到的记忆内容代理，样本是构造题，不代表真实分布。

**真实测试轨迹数据集**（`real-trajectories-labs-1214.json`，评测侧 3 仓 × 3 题，
`real_trajectories_labs` 跨实验目录构建，确定性、不调模型）：blinker / boltons /
jmespath 各 3 题，任务时代的测试文件 × 旧源码 / 修复后源码的逐检查复测——22 个检查
里 18 个是「旧代码失败、修复后通过」的完整复测对，1 个环境异常如实单列，3 个本来
就通过（这些是任务未破坏的旧测试）。9 题的解决点提交全部在截止点之后
（`future_commit`），**零经验卡发布**——参考修复不进记忆，与 `history_receipts`
的记忆侧材料（截止点前祖先提交的相反对）分工明确。

### 事实层新鲜度测量（2026-12-08）

`benchmarks/vertical/fact_freshness.py` 把 F2 的「指定日期 as-of 准确率 / 失效事实误返率」
做成确定性测量：6 个带真值场景（同键撤销、有界计划迁移、临时时间窗、显式更正、别名、
经理→住址两跳）× 10 查询，写入走 `CodingMemory.add` 全路径（含 `reconcile_on_insert`），
查询走 `EvidenceViews` 事实通道，不调用任何模型。「失效」定义为不应在该查询口径下出现的
值（被撤销/被取代旧值、过期区间值、尚未生效的未来计划值）。本轮实测 `as_of_accuracy`
1.0（10/10）、`stale_fact_misreturn_rate` 0.0（0/7）——该数字只覆盖这 6 个构造夹具，是
本地代理指标（`official_score` 恒为 null），不是外部数据集成绩；观测层失效传播未纳入。
[回放结果](../benchmarks/results/fact-freshness-1208.json)

### 写入侧噪音治理（2026-12-08）

E4/E5（`innovation-and-backlog-summary-1205.md`）写入门控新增两类确定性判定，全部零依赖、
无模型调用：E4 临时噪音拦截把「刚才 ping 了一下延迟 20ms」这类命令/调试输出按新原因
`transient_noise` 拒绝——要求有调试信号、无路径/符号/测试引用/围栏/文件名锚点，短句还须带
瞬态标记，长文本须至少 60% 非空行是调试行；E5 跨语言/跨表述去重在词集 Jaccard 之外补判
跨表述重复：一边中文为主、另一边 ASCII 为主，数字/路径字面量签名一致，且归一化
（去大小写与 `_`/`-`）后的硬锚点子集（≥2 个）对齐时判 `redundant`/`conflict_candidate`；
同语言换述留给可选的语义视图，不在本实现范围。写入侧 salvage 规则不受影响（媒体/观测/
事实/验证证据仍豁免冗余拒绝）。这是写入行为改动，**门控抑制比例与下游检索质量影响未重测**，
不声称任何提升；`official_score` 恒为 null。实现与测试见
`src/dmsa/memory/coding/noise.py`、`src/dmsa/memory/coding/admission.py`、
`tests/test_noise_guard.py`（6 项：噪音正反例/锚点豁免/跨语言判重边界/端到端拒绝/
跨作者冲突/数字字面量否决）。

### 派生事实支持边失效传播（2026-12-08）

F2（`innovation-and-backlog-summary-1205.md`）后半段落地为
`src/dmsa/memory/adapters/fact_support.py`：派生事实的支持边（`strong`/`weak`）由上层
显式登记，前提撤销/恢复后确定性传播——仍有落地支持（沿支持边回溯到无派生的活跃前提，
成环不算）→ `recomputed` 且查询照常返回；强依赖且无落地支持 → `stale` 且查询剔除
（`active_filter` 连同 `revoked` 排除）；仅弱依赖 → `uncertain` 保留不升级。显式
`revoked` 不被传播覆盖，`recompute` 是补登记支持后的恢复通道。确定性测量
`benchmarks/vertical/fact_support_lifecycle.py`（4 场景 × 5 查询，写入走 `CodingMemory.add`
全路径、支持边在触发撤销前登记、查询走 `EvidenceViews` 事实通道，不调用模型）实测
`as_of_accuracy` 1.0（4/4）、`stale_fact_misreturn_rate` 0.0（0/1）；结果落盘
[回放结果](../benchmarks/results/fact-support-lifecycle-1208.json)（`official_score: null`，
夹具是构造的最小语义对照，非外部数据集）。既有 `fact-freshness-1208.json` 结果不变。
这是事实层行为与测量的扩展，**对文本赛道成绩的影响未重测**，不声称任何提升。
测试见 `tests/test_fact_support.py`（7 项）与 `tests/test_fact_support_lifecycle_bench.py`
（3 项）。

### 代码锚点 AST 默认抽取（2026-12-08）

第 17 项（`docs/note/dev-status-eval-and-next-steps-1208.md`）的 `defines` 锚点抽取升级为
AST 默认路径（`src/dmsa/memory/coding/code_anchors.py` 的 `_ast_qualified_symbols`）：对还原
后的代码视图 `ast.parse`，注释与字符串里的假定义不再计入，限定链含外层函数
（`Outer.method.inner`，正则兜底只把类算上级、嵌套函数丢中间层）；不能整段解析时
（截断 diff、非 Python）回退既有正则路径，锚点种类仍是 5 类（modifies/mentions/defines/
test/frame）。锚点是确定性抽取，**检索质量与下游成绩的影响未重测**，不声称提升；
`official_score` 恒为 null。调用图、数据流、跨文件依赖推断仍未做。测试见
`tests/test_code_anchors_ast.py`（3 项）。

### 旧测试反馈使用判据（2026-12-08）

第 7 项的判据整理落地为 `docs/algorithms/diagnostic-evidence.md` 的
「何时不该用旧测试反馈（判据）」：从 12-07/12-08 负结果回放（cattrs 三组提示重试、
public preservation/sequence/regression 重试、cattrs-old-tests）归纳 7 条否决判据——
失败 check 无交集、历史 patch 原样套用、旧测试通过当成功代理、回执缺失、异常文本无定位、
输出预算触顶、实验无区分力不下结论。判据是失败模式的经验归纳，**未在新题上验证净增**，
不构成成绩结论；「旧测试反馈在更多题上的验证」仍待模型重跑。

### 观测层同键撤销与 re-promote（2026-12-08）

第 12 项观测层半落地：条件观测的同键有效性替换（TEPA，2608.07429）在
`src/dmsa/memory/kernel/observation_lifecycle.py` 实现——键=`(session, metric, 条件集合)`、
冲突=判定相反，入库时双向归位（终态与写入顺序无关），同 revision 并列矛盾保留出处；
撤销不删原文、决定带 revision 不回溯，`condition_notes` 条件配对按查询口径过滤已撤销
观测，显式 `revoke_observation` / `repromote_observation` + `observation_history` 审计。
言语撤回仍由查询期 `_correct` 处理。观测不带支持边传播（无派生链）。
**对检索质量与下游成绩的影响未重测**，不声称提升；`official_score` 恒为 null。测试见
`tests/test_observation_lifecycle.py`（6 项）。
确定性测量 `benchmarks/vertical/observation_lifecycle.py`（4 场景 × 7 查询，不调用
模型）实测 `as_of_accuracy` 1.0（3/3）、`stale_observation_misreturn_rate` 0.0（0/4），
结果落盘 [回放结果](../benchmarks/results/observation-lifecycle-1208.json)。

### 缺陷根因因果链笔记（2026-12-08）

第 16 项半落地：`src/dmsa/memory/kernel/root_cause.py` 从轨迹原文确定性抽取
「测试失败 → 栈帧 → 修改点 → 引入版本」因果链，`history_chain=2`（默认 `0`，需手动开启）的证据装包附
`[root-cause]` 笔记——`failure` 是 pytest 判定 FAILED 的唯一节点，`frames` 是同一段
失败输出回溯的最深帧，`change` 只从 history-chain 的 `entry` 复制，`introduced` 只认
显式表述（`first bad commit` / `regressed since` / `引入版本`）里的版本号或哈希；缺证据
显式 `missing`，无失败节点不产出。链条不跨段猜链接。**对 Bug 51.52% vs Feature 70.59%
召回落差的影响未重测**（需 AML 重跑），不声称提升；`official_score` 恒为 null。测试见
`tests/test_root_cause_chain.py`（5 项）。

### 判别器对照语料：同一 check 两补丁相反判定（2026-12-08）

第 10 项语料侧落地：`benchmarks/coding/contrast_corpus.py` 从公开仓 `historical-tests`
回执缓存筛「同一 check 在同一相位、多个真实补丁下判定相反」的证据组——判定行原文与
git 提交身份都是真实历史（含 packaging `test_dist_filename` 的 fix #1117 → revert
#1122 → 二次修复 #1128、platformdirs 的两次 fix），消息顺序与补丁围栏按真实相位拼装后
走完整 `mem.add` 写路径。测量用 `trace_selector` 逐门复现 + `contrast_availability.measure`
独立重算（recount 与记录逐项一致），判别产出用 `selector.discriminate` 的常驻计数器
（`dmsa_selector_diagnostic_*`）计数。实测
[对照语料结果](../benchmarks/results/contrast-corpus-1208.json)：`groups_contrast_available`
2、`triggered` 2、`notes_total` 5、`zero_output` 0、`notes_gt_zero_cases` 2——此前冻结语料
`groups_two_states=0` 的零产出确为语料侧缺口，不是判别算法或门限。同提交内翻转 124 个
check 仅作统计不计入对照组；对照组个位数只证明验证指标可判别。**四臂消融仍未跑**，
`official_score` 恒为 null（本地代理指标）。测试见
`tests/test_contrast_corpus_bench.py`（4 项）。另修 `benchmarks/coding/diagnostic_trace.py`
对已删除 `selector.VERDICT` 的残留引用，逐门复现改用共享 `line_verdict`（与
`selector._discriminate` 同口径）。

### 对照语料批量采集与双相位测量（2026-12-08）

第 10 项批量半程：`contrast_chains`（确定性链挖掘）+ `contrast_runs`（真实 pytest 回执）
+ `contrast_collect`（绝不覆盖既有回执，失败如实记 errors）+ `contrast_two_phase`
（单相位→双相位升级：revision=该提交真实判定、task=各 check 解决点真实判定，逐行可
追溯 resolution 映射）+ `contrast_corpus --cache`（按组 check 摘行测量）。实测
[采集清单](../benchmarks/results/contrast-collect-1208.json)（17 链 / 38 新回执 / 23
errors）、[双相位升级](../benchmarks/results/contrast-two-phase-1208.json)（50 升级 /
220 原样复制）、[批量测量](../benchmarks/results/contrast-corpus-batch2-1208.json)：
挖掘对照组 16（此前 2），`groups_contrast_available` **12**、`triggered` 16、
`notes_total` 52、`zero_output` 4、`notes_gt_zero_cases` 12。判别器可见性结论（真实
系统属性，非造数）：失败判定行只有落在补丁前（`before_test` span）且会话内存在通过
事件（建卡）时才进入证据，全失败会话的失败证据不可见；`evidence_fields` 48 行证据预算
在 10+ 成员对照组截断失败侧（4 组 zero_output，观测到 8/11 成员）。测试见
`tests/test_contrast_chains.py`（7 项）、`tests/test_contrast_collect.py`（6 项）、
`tests/test_contrast_two_phase.py`（6 项）。对照组小样本不估计真实分布；
`official_score` 恒为 null（本地代理指标）。

### B3 区分力消融：判别侧预检（2026-12-08）

第 2 项四臂消融的判别侧前提：`contrast_arms` 从对照语料真实判定行构造等长证据对
（长度差 ≤5%）——臂3 = 同一 check 相反判定两行（能区分两个解释），臂4 = 同状态
两行（不能区分）——逐对走完整写路径后测判别器诊断笔记。实测
[判别侧预检](../benchmarks/results/contrast-arms-1208.json)：臂3 89/89 对
`notes>0`（每对恰 2 条）、臂4 0/228 对，`arm3_minus_arm4_notes_gt_zero` = 89，
判别侧区分力前提成立。笔记数确定性双峰（2 或 0），只用 `notes>0` 作信号。
**solver 侧整题净增（臂3 − 臂4，分仓库 bootstrap 95% 下界 > 0）需模型评测重跑，
仍是 B3 的完整结论所缺的半程**；`official_score` 恒为 null。

### 代码结构关系推断：调用图 / 数据流 / 跨文件依赖（2026-12-08）

第 17 项剩余半程：`coding/code_structure.py` 在证据代码文本上做确定性 AST 结构推断——
调用图（函数限定名 → 被调名字链，`self.`/`cls.` 前缀归一、嵌套函数各归各作用域）、
数据流（返回值来源符号 → 函数，本地赋值回溯、内建名剔除）、跨文件依赖（`import`/`from`
目标模块，相对导入保留点前缀）。只做静态语法推断，动态目标不追踪，解析失败回退为空；
单段文本最多 32 条结构边。写入路径（`storage_write` / `consolidation_store`）自动把结构
边写入 `code_relations`（`calls_symbol` / `returns_from` / `imports_module`），与显式
锚点关系一起被 `relation_window`（默认关闭，需手动开启）同目标扩展消费。测试见 `tests/test_code_structure.py`
（7 项）；全量 `pytest tests -q --no-cov` **2190 passed**、ruff/mypy 干净。
**对检索质量与成绩的影响未重测**，不声称提升；`official_score` 恒为 null。

代码视图解析随后补强（2026-12-08 续二十一/二十二）：对话式历史切片（正文 + 围栏 /
统一 diff 片段）此前整段 `ast.parse` 必失败，真实语料实测结构边为 0，AST 默认路径
完全不触发。补强后视图三层取用（围栏块逐块 → diff 还原整段 → 顶层 def/class 切块），
冻结确认集 657 条唯一消息中 32 条产出 87 条边（写入切片侧 212 条）。同库消融
（`benchmarks/coding/structure_replay_probe.py`，删边前后对比，默认与
`relation_window=3` 两臂）**测得检索侧边际影响为 0**：212 条边的存在与否不改变
134 例金标的 top-5 召回与 NDCG。即机制已可判别、数据面已完整，但不声称该语料上
有检索提升；`official_score` 恒为 null。

### 回放门禁 v3：透明度维度纳入晋升条件（2026-12-08）

第 19 项落地：`offline-rsi-gate-v2` → `offline-rsi-gate-v3`。`CaseResult` 增加两个可选
逐例测量维度——`supersession_delivery`（取代信息送达率）与 `provenance_accuracy`
（provenance 正确性），由 `run_replay` 的可选 `transparency_scorer` 逐例测量，`None` 表示
未测量。门禁新增规则：测量维度在全报告「全测或全不测」（防止只挑有利样本混入晋升理由）；
测量后逐例不得回退；其严格改善与 recall/NDCG 一样满足晋升条件，并豁免「没有收益的样本
不允许变贵」的成本规则——标记文本本身有 token 成本，这就是 OPEN_ISSUES #7 要求的重标定。
未测量报告的裁决与 v2 逐条相同；`gate_version` 仍是严格相等校验，规则集长大后历史证据
需重放才能注册。实测
[lineage 配对回放](../benchmarks/results/lineage-replay-gate-v3-1208.json)：`lineage_window=1`
以送达率 0.00→1.00 严格改善、provenance 1.00 平、recall/NDCG 1.00 平，`gate_passed: true`
（晋升记录）；同语料不带 scorer 的未测量报告按 v2 规则拒绝（拒绝记录）。顺带修复
`benchmarks/coding/lineage_replay.py` 的合成语料：旧两轮消息在现行写入管线下产生不了
取代关系（`_build_cases` 全部跳过，旧结果 `cases: 2` 已不可复现），改为符合 kernel 取代
语义的三事件序列（早期补丁通过 → 同补丁失败验证 → 最终修复通过）。测试见
`tests/test_replay_gate_transparency.py`（9 项）。`official_score` 恒为 null（本地代理指标）。


### `[episode]` 卡节点化：PMD 式 DAG 视图（2026-12-08）

第 20 项落地：经验卡从「只记派生层边」升级为 lineage 图的一等节点。新增
`coding/episode_dag.py`：`CodingMemory.dag_view(user_id, node_id, hops, as_of)` 以
任一切片/经验卡为中心做确定性双向遍历，返回 PMD 四个面——`parents`（派生来源链）
/ `children`（派生卡链）/ `siblings`（同源共派生）/ `versions`（`SUPERSEDED_BY`
取代链，旧 → 新）+ 视图内具名边。`hops` 1..8、节点上限 200、`as_of` 不回溯；
原文表仍是唯一事实来源，不复制进 pmd 存储、不做语义推断。测试见
`tests/test_episode_dag.py`（5 项）。**对检索质量与成绩的影响未重测**，不声称
提升；`official_score` 恒为 null。

### 条件化冲突分支：同条件互斥才冲突（2026-12-08）

第 21 项落地（离线确定性口径）：`episode_versions` 增加 `cond` 列（旧库自动迁移），
失效与取代只在同条件之间发生——失败判定只失效同条件的有效版本，新卡只从同条件
的已关闭前驱接 `SUPERSEDED_BY`；不同条件的卡并存为分支，互不取代。条件抽取零
依赖：只认验证消息里的显式观测行（复用 kernel 观测抽取器，口述条件句或
`<cond>=` 标记），同键异值视为歧义回退无条件；`coding/conditional_branch.py`
提供 `event_conditions` / `active_branches`。这实现了 OPEN_ISSUES 4.4 目标语义
的确定性子集。**2026-12-12 补充**：隐式条件的语义抽取以离线可选路径落地——
`coding/implicit_conditions.py` 用注入的文本模型从验证消息自由文本抽环境/场景
限定词，确定性严格校验后与显式条件融合（显式键优先，模型只补缺，同键异值歧义
回退无条件），`rekey_conditions` 离线重算 `episode_versions.cond`（原子提交，
不重放历史失效/取代）；写入路径零依赖不变。抽取质量为合成夹具探针口径
（`benchmarks/results/implicit-conditions-probe-1212*.json`，N=8，本地代理指标，
非语料级准确率），语料级准确率未测。测试见
`tests/test_conditional_branch.py`（5 项）与 `tests/test_implicit_conditions.py`
（8 项）。对检索质量与成绩的影响未重测，不
声称提升；`official_score` 恒为 null。

### 七开关配对回放：默认值证据与「需手动开启」标注（2026-12-08）

第 18 项半落地：`benchmarks/coding/switch_replay.py` + `switch_corpus.py` 对
`relation_window` / `verification_weight` / `observation_weight` / `slot_packing` /
`history_chain` / `applicability` / `lineage_window` 七个 SearchPolicy 开关逐个构造
最小合成语料，单变量跑 `run_replay` + `offline-rsi-gate-v3` 配对检索回放（每开关
2 例）。实测 [switch-replay-1208.json](../benchmarks/results/switch-replay-1208.json)
（`official_score: null`，`evaluation_type: synthetic_proxy_not_official`）：

| 开关 | 值 | recall 默认→开启 | token 变化 | 机制探针 | 门禁 |
|---|---:|---:|---:|---|---|
| `relation_window` | 3 | 0.00→1.00 | +63.2% | 共享 `touches_file` 目标 2 片 | 通过 |
| `verification_weight` | 1.0 | 1.00→1.00（命中集不变） | 0% | 补丁源切片 +0.0025 分 | 拒绝 |
| `observation_weight` | 1.0 | 0.50→1.00 | +116.3% | 配对观测笔记送达 | 通过 |
| `slot_packing` | 1 | 0.75→1.00 | −1.1%（预算合规） | trigger/location/validation 槽位 | 通过 |
| `history_chain` | 2 | 1.00→1.00（命中集不变） | +29.4% | `[history-chain]` 回执送达 | 拒绝 |
| `applicability` | 1 | 0.50→1.00 | −13.5% | 拒答诊断替换误用组 | 通过 |
| `lineage_window` | 1 | 1.00→1.00（透明度 0→1） | +26.6% | 取代送达 1.00、provenance 1.00 | 通过 |

**口径边界**：语料全部是自建最小对照，只证明每个开关的机制可判别，不估计真实分布、
不构成默认值证据；token 变化比率在小语料上不稳定，预算合规口径为 ±5%。因此七项
默认值全部保持 `0`，文档每处标注**「需手动开启」**；改默认值需要真实语料上的配对
净增与预算合规证据。测试见 `tests/test_switch_replay.py`（5 项）。对检索质量与成绩
的影响未重测，不声称提升；`official_score` 恒为 null。

### 完整证据组合：同预算下按整组覆盖交付（2026-12-14）

**2026-12-15 更新**　03 已将登记前提和来源头纳入实际装包。小池的独立枚举核验及开发集持平结果见[03 对照实验](note/1214创新方向/plan-1215/03-sets-experiments.md)。下文数字保留为上一轮记录。

第 19 项半落地：`src/dmsa/memory/kernel/evidence_{models,text,relations,groups,choice,
render,sets,adapter,exact,baseline}.py` 提供"同一预算下优先交付能共同支撑完整结论的证据
组合"的规则版实现，属 L1 记忆层内核，不新增 HTTP 参数、不改写原文、不改写既有
score。设计依据见 [algorithms/1214-sets.md](algorithms/1214-sets.md)。

算法要点：查询的子问题（facet）由关键词规格确定性匹配到候选；组来自明确引用
（`requires`，或正文里"按/见/依据"等标记词紧邻别名）、上游登记支持组与单条组；
组只有在依赖齐备、无冲突、版本与生效期相容时才"完整"，完整组按新增覆盖的必需
子问题权重贪心选择并做一次替换；预算装不下完整组时只交付带 `[证据边界] 缺少同批
必要前提: …` 的部分依据；渲染后逐条复核必要原句、否定与限制原句是否仍可见，
裁剪切掉"不适用"时整块撤除并补边界说明。组宽上限 4、候选池与组数在入口截断，
不做无界组合枚举；小池另提供离线穷举参照（≤16 组）。

合成样本对照（A/B/C 三条复述一般规则，D 写北京按乙表，E 给乙表 650 元；字符预算
100、token 预算 1000、条数上限 20）：

| 策略 | 交付 | 必需子问题覆盖 | 错误拼接 | 最终长度（字符/token） |
| --- | --- | --- | --- | --- |
| 相似度排序 | A、B | 0 / 2 | 0 | 92 / 52 |
| 简单去重 | A、B | 0 / 2 | 0 | 92 / 52 |
| 相关性 + 多样性 | A、B | 0 / 2 | 0 | 92 / 52 |
| 完整证据组合 | D、E | 2 / 2 | 0 | 73 / 37 |

**复核补充**　同一份报告脚本扫 35/60/80/100/200/4000 六个字符预算点：组合算法
在 80 字符起即可拿到 2/2 必需子问题，逐条排序要到 4000 字符才追平覆盖，且要多用
142 字符、80 个 token；预算收紧到 35 时组合算法返回空正文并标出未覆盖子问题，
逐条排序会送出缺金额、缺边界说明的单条依据——这是"说不清边界就不交付部分依据"的
刻意取舍，属于已知反例而非静默降级。

**第二阶段(影子实验)　已落地固定提案回放**　`kernel/evidence_proposal.py`
校验模型提名(只允许 groups/duplicates/conflicts 三个数组与已知编号),按
`shadow_only` / `reject` / `discard` 三种结果处置:结构错误、越权编号、空组、重复
编号、组宽超限、同源复述不成立、跨版本或过期表拼接一律 reject;提案基于旧版本
一律 discard;全部通过才给 shadow_only。`kernel/evidence_shadow.py` 是默认关闭的
影子通道:关闭时不解析回包、不建任务、不出站,计数为零;开启时只产出隔离记录,
`applied` 恒为 False,并在撤权、回包过期与版本落后时直接丢弃。固定夹具
(`design/proposal-fixtures.json` direction=03)回放实测:valid→shadow_only(会多出
D,E)、invalid→reject(组的表版本不一致: D, F)、stale→discard(提案基于版本 2, 当前
版本 3)。`kernel/evidence_integration.py` 提供接线适配器,把真实 `SearchHit` 还原成
候选并产出复核过的证据块;`tests/test_evidence_integration.py` 用真实
`CodingMemory.add`/`search` 跑通该路径。**真实模型推理未执行**,模型效果、延迟与
费用未测;提案校验的召回率也未测(仅 3 个固定样例,英文表名与无版本号的表未覆盖)。
05 的 `kernel/support_sets.py` 已直接调用本方向的 `select_sets`、
`candidates_from_messages` 与 `FacetSpec`,接口契约已对上;其注释指出的"子问题
规格需要答案成分(金额 → 650),只能由模型或领域词典给出"仍是待联调项。

**口径边界**：语料为自建合成样本，只证明"整组选择能在等预算下多覆盖子问题且不增加
错误拼接"，不估计真实分布，不构成默认值证据；未接入公共检索路径，对既有 Search
结果无影响，故不声称任何检索质量或成绩提升；`official_score` 恒为 null。测试见
`tests/test_evidence_sets.py`（20 项）、`tests/test_evidence_render.py`（11 项）、
`tests/test_evidence_relations.py`（12 项）、`tests/test_evidence_metrics.py`（3 项），
合计 78 项（含第二阶段的 `tests/test_set_proposal.py` 21 项、`tests/test_set_shadow.py`
5 项与真实检索路径的 `tests/test_evidence_integration.py` 6 项）；对照指标与影子回放
可用 `tools/evidence_sets_report.py` 逐行复算。05 的 `tests/test_sets_wiring.py`
（5 项）亦通过，说明 05 调用本方向 `select_sets` 的路径未被第二阶段改动破坏。

**接线更新（05，2026-12-15）**　03 现经 `SearchPolicy.evidence_sets`（默认 0，环境变量
`DMSA_FEATURE_EVIDENCE_SETS`）进入证据装包：只在候选条数超过 `top_k` 或正文字符总数超过
预算时采用它的交付顺序，装得下时保持相关度顺序；带完整依据的结论由 05 登记为成套组。
子问题规格目前由查询词派生，完整的答案成分规格待第二阶段联调。接线细节见
[algorithms/1214-state.md](algorithms/1214-state.md) §6.4。

### 条件化局部更新：guard 维度 + 覆盖决策表 + 带版本覆盖事件（2026-12-14）

12-14 六方向之 01：`kernel/scope_revision.py` + `kernel/scope_guards.py` +
`adapters/claim_*.py` + `coding/scope_store.py` + `coding/scope_reconcile.py`，属 L1 记忆层，
写入路径默认开启、不改变公共 Add/Search 请求与响应；读路径经
`SearchPolicy.scope_revision`（默认 0）接入。设计依据见
[algorithms/1214-scope.md](algorithms/1214-scope.md)。

- **条件化局部更新**（本方向）：一次写入只更改被明确覆盖的范围；guard 维度键值 +
  左闭右开有效期窗口表达适用条件，覆盖决策表区分 ADD/REPLACE/EXCEPT/RETRACT/UNCERTAIN
  五档，带版本覆盖事件（scope_overrides）保证历史回看不倒流。对应 CAVE-Mem
  （arXiv:2610.00238）的免训练经验适用判断与 HabitusMem（arXiv:2611.25855）的偏好范围
  与变化研究。
- **同键撤销的范围感知扩展**：fact_supersede 的同键有效性替换增加范围相斥判定，沿用
  TEPA（arXiv:2608.07429）的撤销-审计-复活语义。
- **更正保护**：相似去重的例外通道（实质性更正词 + 金额差异），对应 STALE
  （arXiv:2605.06527）指出的隐式冲突丢失问题。

**口径边界**：断言文法首版只覆盖中文（工作日/周末偏好、显式金额修订、带起止日的例外），
英文句子不登记断言，所以 `scope_revision` 在英文语料上不触发；读路径对检索质量的
影响未重测，不声称提升；`official_score` 恒为 null。

### 库内证据复查：首轮线索驱动的只读补查（2026-12-14）

12-14 六方向之 02：`memory/kernel/recheck*` 与 `memory/coding/recheck_lookup` 是「记忆驱动
的主动验证」在双接口约束下的库内收缩版：只根据首轮证据露出的线索在同 scope、可见版本
与有效日内做一次只读补查，并把「明确更正 / 跨范围更新 / 未决冲突」分开交付。它验证的
是证据选择的可复算代理指标（每百次补查净纠错、旧值混入、补到未交付、P95 额外读取），
不构成外部 Agent 成功率结论，也不属于论文已验证的 DAG/SGA 创新点。读路径经
`SearchPolicy.recheck`（默认 0）接入，接线见 [algorithms/1214-state.md](algorithms/1214-state.md)
§6.2；设计依据见 [algorithms/1214-recheck.md](algorithms/1214-recheck.md)。`official_score`
恒为 null。

### 证据定位：字符区间契约与整句装配（2026-12-14）

12-14 六方向之 04：`memory/kernel/source_span.py` 与 `kernel/span_*.py`，属 L1 记忆层；
经 `SearchPolicy.source_span`（默认 0）接入证据装包（片长 > 600 字符才定位）。设计依据见
[algorithms/1214-span.md](algorithms/1214-span.md)。

- **问题**：生成式记忆在返回摘要或结论时不携带原始依据，引用无法核验；直接让模型改写
  引文又会引入伪造。
- **方法**：证据定位（Evidence Span Grounding）——在已授权原文上以左闭右开字符区间为
  唯一坐标，锚点（逐字引文或 AST 符号）驱动确定性定位；小节标题、生效日期、适用主体、
  否定例外按优先级整句装配；身份（摘要）、权限、版本三重前置核验；失败按原因降级且
  不产生正文。
- **贡献**：(1) 三种坐标（字节/行号/归一化）不得混用的区间契约与构造性逐字核验；
  (2) 同名多义的标题/限定语两级消歧与"拒绝任意挑选"的歧义暴露；(3) 整句粒度的预算
  装配，保证否定词与适用条件不被截断（不截成反义）；(4) 不可见、未知、已撤销三态与
  定位失败九种原因的完整降级分类。
- **评测**：完整定位率（目标句与全部必要限定同时交付）、逐字还原率、错误同名来源率、
  越界次数、拒绝正确率、平均返回长度；与固定窗口同预算对照。所有数字来自本地临时库
  与合成样例，`official_score: null · 本地代理指标`。

### 失效传播与历史一致性：证据状态层与公共读取路径（2026-12-14）

12-14 六方向之 05：`src/dmsa/memory/kernel/support_*.py` + `coding/support_api.py` 提供
"证据状态层"的规则版实现，属 L1 记忆层，不新增 HTTP 参数、不改写原文、不改写既有 score；
读路径经 `SearchPolicy.support_state`（默认 0）接入。05 同时负责公共读取路径的接线与
最终集成。设计依据见 [algorithms/1214-state.md](algorithms/1214-state.md)。

算法要点：四态（有效 / 待补 / 争议 / 撤销）与固定顺序的自身判定（可见性 → 显式撤销 →
事件账本 → 01 的可见断言 → 信任 → 有效期 / 主体状态 / 自述有效期 → 同键现行）；事实、
切片、原文行、断言统一编址，节点 ID 自带作用域；一条完整理由是一个组（组内全必需、
组间任选；组声明在前提之外的来源根失效时整组不可用，同源的转述不算独立支持），只认有原件可追溯的显式因果引用（`This is because …`）与调用方登记，相似不
算依赖；读取时从种子向上取前提闭包求最小不动点，循环引用不能自证、重复入队由队列去重
吸收、邻域有上限（超出按待补，宁可不交付）；依赖边、显式决定、状态行都带版本，后来才
写入的失效不进入更早的回看；闸门核对切片承载的断言行而不是整段文字，全部行失效才整条
不交付，部分失效只收窄或就地留说明。读取不依赖缓存，读取重放 / 独立全量重算 / 增量
累加器三实现逐节点互证。

停用策略对照（合成依赖图，真值 = 独立全量重算，12 轮随机撤销根节点）：

| 图 | 结论核对 | 全停 误停 | 全部来源失效才停 漏停 | 分组 误停 / 漏停 |
| --- | ---: | ---: | ---: | ---: |
| 交叉 20×10（270 组） | 2400 | 1371 | 1021 | 0 / 0 |
| 交叉 40×20（1080 组） | 9600 | 5426 | 4167 | 0 / 0 |

传播成本（一次撤销后的增量同步，含落盘）：220 / 840 / 2220 节点的图上分别为 5.6–6.7 /
20–24 / 62 ms，整体重算并落盘为 5.1 / 18.7 / 54 ms——准确性相当，但**局部更新没有
成本优势**（不设写入钩子时必须逐节点重算自身判定才能找出种子）。按设计判据，累加器
不在写入路径上维护，只作审计与互证用途。读写开销：Add 延迟开关前后相当（P50 1.2 →
1.3 ms），Search 中位数 2.6 → 3.0 ms，写后首次检索 2.6 → 6.2 ms（惰性物化，下一次检索
即可见），support 表额外存储 3.8 KB、全关时为 0。全部数字可用
`tools/support_policy_report.py` 复算。

06 成对题回放（21 题 / 46 检索点，`--arm` 对照，本地图）：基线成对全对 13/21、逐点
31/46、旧值混入 7/46 → 核心组合（01+05）16/21、35/46、3/46，改对 3 题、改错 0；关掉 05
的消融组回到 13/21，即成对、逐点与旧值混入的改善全部来自 05 的 `support_state`；02/03/04
只让首条有效 +1~2，成对指标不变；延迟中位数 3.35 → 4.49 ms（全开 5.05 ms）。续期确认集
（2 题）基线 0/2 → 2/2。归档中文诊断样例（7 组 / 34 次检索，按含义核对目标来源）
20/34 → 33/34，且只在 01 与 05 一起开时成立——01 的断言文法只认中文，只开 05 时带条件的
偏好查询反而变差。**未见确认集（8 题）三组同为 4/8，收益未迁移**：失败集中在
事实抽取器句式之外的同主语取值更替（is named / expires in / is on）。

**口径边界**：语料为自建合成题，只证明"依据失效后不再作现状、独立依据仍成立、历史回看
不倒流"可判别，不估计真实分布，样本不足不做显著性结论；抽取覆盖度之外的取值更替不在
本层规则内；真实模型效果、延迟与费用未测；`official_score` 恒为 null。测试见
`tests/test_support_*.py`（含来源根、索引延迟与停用策略对照的回归）、
`tests/test_validity_window.py` 与四份 `tests/test_*_wiring*.py`。

### 失效传播（05）第二阶段：属性更替、账本驱动同步、影子实验与接线补齐（2026-12-15）

承接上一节，四项改动都在 L1（`src/dmsa/memory/kernel/`、`adapters/`），仍不新增 HTTP 参数、
不改写原文与既有 `score`。细节见 [algorithms/1214-state.md](algorithms/1214-state.md) §17–§19。

- **单值属性取值更替**（`support_property_grammar` / `_rules` / `support_properties`）：上一节
  「抽取覆盖度之外的取值更替不在本层规则内」这一条已补上一部分——名字、到期、时间、数额四类
  天然单值的属性按 (主体, 属性) 只保留最新一档取值，句首的生效日决定何时取代；带窗口的状态
  陈述与中文的几种更正句式仍不认。旧确认集 4/8 → 6/8（改名、换发两题，只开 05 即生效）。
  登记（`support_properties`）只发生在证据状态层的读取、同步触发的扫描里，随 `support_state`
  生效，不在默认写入路径上；
- **账本驱动的增量同步**（`support_seeds` / `support_reverse` / `support_settle`，触发器维护的
  `support_edits`、反查表 `support_roots`）：上一节「局部更新没有成本优势」的结论**已修订**。
  种子从各本账取（决定、事实、事实事件、状态行与属性陈述、切片信任水位、结构变更日志），
  再沿反查取下游闭包、只在受影响集合内重算。合成图上小范围变更比单独跑整体重算快 1.5–30 倍
  （2220 节点图改顶层 3.9 ms 对 114 ms）；波及大半个图时同步器自己退回整体重算。两次运行的
  绝对毫秒相差约 1.75 倍（机器状态），比值稳定。读取路径仍不消费累加器；
- **05E 影子实验**：模型只提名依赖组，程序校验（时序 → 编号白名单 → 并根 → 每组要有自己的
  原件），通过的提案只在临时副本里生效并与独立全量构图对照；未注册供给器即空操作。**触发点
  没有接进写入路径**（任务由评测工具显式构造，内核不读档位），是尚未完成的联调。真实模型
  实测（本机 Ollama，零费用，42 个合成任务 / 模型，真值只在评测端）：qwen3:4b 净纠错 +16
  （13 变好 / 0 变差），热调用 P50 0.77 s、全部在 5 s 内；qwen3:8b 净纠错 +8，P50 1.89 s，
  19/42 被校验器以「并根后相同」拒绝——更大的模型反而更差，未为它放宽规则。正式表改动 0，
  偏移 0，回看历史差异 0；
- **代为接线的两处**：01 的英文断言文法（`adapters/claim_english*`，`parse_claims` 按行路由；
  写入侧无条件执行，全关时检索结果逐点相同）与 03 子问题规格的领域词典
  （`support_spec_lexicon`，随 `evidence_sets` 生效）。06 回放器（24 题 / 52 检索点）同一棵树上
  的开关对照：01+05 由 18/24 · 41/52 到 23/24 · 52/52，全开由 18/24 · 42/52 到 23/24 · 52/52；
  只开 05 41 → 45/52。旧确认集 6/8（两道未过题都不在 05：一道是 gold 的裸数字撞上来源头的
  消息哈希，一道是判分口径），续期确认集 2/2。延迟中位数（空闲时）baseline 3.4 ms → 全开
  6.4 ms；
- **未见集**：旧确认集按已见处理；新增按种子出题的生成器（`tools/confirmation_set_gen.py`，
  06 的题库格式，静态自检 + 加载器核对）。冒烟种子 7（32 题 / 72 点，已见）全开 23/32 · 56/72，
  未过项是中文更正句式与零字面重叠的问法；交接种子 20261215 只生成、未评测、未逐条看。

**口径边界**：全部为自建合成题与本地回放，`official_score: null · 本地代理指标`，不估计真实
分布；影子实验的效果不能换算成 06 套件上的收益；除 qwen3:4b / 8b 外没有测过任何模型。
全量 `pytest tests` 3148 passed、覆盖率 90.44%；ruff 与 mypy 全绿。

### 反事实评测：成对题 + 独立判分器（2026-12-14，2026-12-15 更新）

第 22 项落地: 新增 `benchmarks/memory_api/`（输入与答案分离的成对题库、独立评分器、
HTTP 回放、专项指标、实验分组与基线冻结）。24 道反事实题（9 道通用 + 15 道方向专项,
覆盖 01–05）经 `POST /add` / `POST /search` 实测, 当前副本基线成对全对率 14/24,
必要证据覆盖率 52/52, 首条有效率 36/52, 旧值未标注混入率 9/52, 跨作用域污染率
10/52, 完整证据组合成功率 3/4, 限制条件保留率 1/2, 原文可核验率 97/97, 字符区间
准确率 84/84, 历史回看正确率 1/1。评分器自测: 错误答案误放行 0/4, 错拒 0/1。
联合复测: 核心组合（01+05）改对 3 题、改错 0、新缺陷 0, 变化 4/52 个检索点;
**单方向对照**（只开一个开关）显示收益全部来自 **05 的 support_state**（改对 3）,
02 改变 7 个检索点但不改判定, 03 改变 1 个, 01 与 04 在本批题上 0 个;
消融（关掉 01 或 05）结论一致。不一致题对只有 3 个, 样本不足, 差异不显著,
不得据此宣称收益。另建 8 道**未见确认集**（不同领域/实体/表达, 未参与调评分规则）
用于检验泛化, 实测核心组在确认集上 0 变化 —— 收益窄, 只见于「事实失效」一类。
复核另查出并已修: 04 的句子切分只认中文句末标点, 英文长文本无法定位（已补
`span_boundaries.py` 与英文回归用例, 修复后上下文少 17%）；01 的断言抽取第一阶段
只覆盖中文句式（验收口径已收窄并写入 `1214-scope.md`）；05 的「查询期按有效期
过滤」尚未实现（`valid_at` 目前不参与过滤）。测试见 `tests/test_memory_api_judge.py`;
*成对全对率等为本地代理指标, 非语料级官方成绩; official_score 为 null*。
