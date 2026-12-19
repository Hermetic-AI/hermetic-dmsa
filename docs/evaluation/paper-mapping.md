# 记忆研究与代码映射：六个方向的相关工作

同一份证据可以在三个地方出错。它可能早已过期，可能缺了一段前提，也可能在最后摘录时被切掉。本轮还把原文交付要求与查询条件分开检查，分别统计范围误拒、必要原件缺失、旧值混入和正确留空。当前候选还会核对原授权、交接双方及签字人，并按原件编号记录第一次丢失与最终交付。成组原件核对由多个开关共享。单独检查只说明规则在给定材料上的表现，系统效果以同题比较为准。论文提供对照思路，表里的验证结果以[本项目实测](progress.md)为准。

[LongMemEval](https://arxiv.org/abs/2410.10813)提出按时间扩展查询。这里的[检索实验](../algorithms/coding-memory.md)先固定可见候选，分开检查词面重复计分和时态次序，再核对装包是否保留正确排序。开发样例的首位命中率只反映原件排序。

在条件化局部更新实验里，P7.1 将历史提取和问题选证分开，P7.2 再按对象、关系与成员回放。两组共用事件和查询判断，单独统计回放改变了几题。相对旧版的变化还包括选证提示和输入结构，不能全部归给增量提取。

| 方向与项目实现 | 相关工作 | 可检查的差别 |
| --- | --- | --- |
| [01 条件化局部更新](../algorithms/1214-scope.md) | [SERAC](https://arxiv.org/abs/2206.06520) · [TOKI](https://arxiv.org/abs/2606.06240) | 更正只覆盖限定范围。补录旧事实时，分开检查生效日和已知版本。 |
| [02 库内证据复查](../algorithms/1214-recheck.md) | [FLARE](https://arxiv.org/abs/2305.06983) · [Self-RAG](https://arxiv.org/abs/2310.11511) | 依据首轮线索决定是否在库内只读补查。保持过滤条件和读取行数相同再比较。 |
| [03 完整证据组合](../algorithms/1214-sets.md) | [HotpotQA](https://arxiv.org/abs/1809.09600) · [Scoring a Set](https://arxiv.org/abs/2607.05712) | 同样的材料和预算下，核实多条前提能否一起交付。 |
| [04 原始证据定位](../algorithms/1214-span.md) | [ALCE](https://arxiv.org/abs/2305.14627) · [FullCite](https://arxiv.org/abs/2606.07130) | 将引文逐字放回原件，检查版本、位置、条件和例外。 |
| [05 失效传播](../algorithms/1214-state.md) | [TOKI](https://arxiv.org/abs/2606.06240) · [When Evidence Changes](https://arxiv.org/abs/2610.03902) | 一条支持路径失效后，检查其他完整路径和历史查询。 |
| [06 反事实评测](../algorithms/1214-eval.md) | [CheckList](https://arxiv.org/abs/2005.04118) · [LongMemEval](https://arxiv.org/abs/2410.10813) | 比较两侧原文和取值变化，先验证评分规则可满足。 |

## 01 条件化局部更新的衍生研究 { #scope-studies }

[研究总览](../algorithms/1214-scope/research.md)将三个问题分开验证。下面列出截至 2026 年 12 月 18 日核读的论文和对应实验。链接中的 arXiv 版本按预印本解读。各论文的数据集、评判模型和分母不同，分数不能横向排名，也不代表 DMSA 已复现。

### [01.1 语义条件提取](../algorithms/1214-scope/extraction.md)

| 原文与定位 | 论文测了什么 | 本项目据此增加的检验 |
| --- | --- | --- |
| [MIMO，表 2](https://aclanthology.org/D19-1029.pdf#page=7) | BioCFE 科学文本，同组 BERT 的条件元组 F1 从 79.16 到 81.64 | 把条件识别和绑定分别标注，增加跨句和一对多绑定 |
| [ConditionalQA，§5.2 表 2](https://aclanthology.org/2022.acl-long.253.pdf#page=7) | 有条件答案子集上，FiD 只计答案精确匹配 45.2，连同条件计分 4.7 | 同时报告值正确率与条件整组正确率，两者之差不等于漏检率 |
| [MDCR，§4.3 表 1](https://aclanthology.org/2024.findings-emnlp.667.pdf#page=7) | GPT-4o 零样本，提供人工条件、满足性和文档关联后，严格条件答案 F1 从 46.8 到 57.2 | 分别替换中间结果，查清错误出在漏读、绑定还是条件判断 |
| [HabitusMem，附录 D.1 表 6](https://arxiv.org/html/2611.25855v1) | 10 个撤回探针均写明撤回，两个下游模型分别只答对 1 个、2 个 | 对同一请求分别检查存储、检索和最终使用。小样本仅用作失效案例 |

**部署估算依据**　[PP-UIE](https://github.com/PaddlePaddle/PaddleNLP/blob/develop/llm/application/information_extraction/README.md) 和 [GLiNER2.5 Multi](https://huggingface.co/fastino/gliner2.5-multi-v1) 作为候选提取器。显存参照 [Qwen3 官方 Transformers 基准](https://qwen.readthedocs.io/en/latest/getting_started/speed_benchmark.html)，8B、14B、32B 单卡 AWQ INT4 对应 7,113、11,020、20,795 MB。按核读日的 [DeepSeek 计价表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，高峰未命中缓存时，每百万输入及输出 token 分别按 Flash 2 元与 8 元、Pro 9 元与 27 元计算。这里只估算文本调用，不含图像识别或部署运维。

### [01.2 领域自适应条件表示](../algorithms/1214-scope/schema.md)

已实现[可选 Python 字段注册与回放](../api/api-reference.md#adaptive-schema)。首版以核准的定义和单值反例约束合并，尚未复现以下论文的跨域和多模态实验。

| 原文与定位 | 论文测了什么 | 本项目据此增加的检验 |
| --- | --- | --- |
| [EDC，§4.2.2 表 2](https://aclanthology.org/2024.emnlp-main.548.pdf#page=8) | WebNLG 关系归一后种类从 529 降至 200，人工三元组精度从 0.982 降至 0.956 | 同时测错误合并、同义拆分和新领域的人工核准量 |
| [DIAL-KG，表 3](https://arxiv.org/html/2603.20059v1) | Kubernetes 发布记录去掉指代对齐，软撤销的 D-HP 从 0.985 降至 0.322 | 已经撤销的记录有多少依据充分，应撤而未撤的有多少，分开统计 |
| [Task-Specific Agent Memory，§6 表 3](https://arxiv.org/html/2609.29144v2) | 8 条代码修复任务流，改变检索范围后平均轨迹效用从 0.713 到 0.816 | 对照人工给定和自动判断的任务类别，测未见仓库的误用 |
| [MHG-Mem，§4.3 表 2、3](https://arxiv.org/html/2610.29995v1) | 三个多模态基准的平均裁判分，完整系统 73.28，去掉原件检查 69.84 | 对照转写文本与原件回查，另标注行列、图像区域和音视频时间段 |

### [01.3 跨场景记忆修订](../algorithms/1214-scope/revision.md)

[可选领域修订接口](../api/api-reference.md#domain-revisions)已接入核准字段、版本回看和提交前检查。用只换岗位的查询检验范围外误改，用重复请求和竞争提交检验版本一致性。以下论文的派生计算、任意冲突排序与独立实测尚未全部覆盖。

| 原文与定位 | 论文测了什么 | 本项目据此增加的检验 |
| --- | --- | --- |
| [SERAC，表 4](https://arxiv.org/pdf/2206.06520#page=7) | 事实核查任务的范围外分类，简单样本准确率 99.3%，困难样本 70.6% | 构造只差一项条件的相邻记录，直接查旧值是否被误改 |
| [WorkMem，§4.3、§4.5](https://arxiv.org/html/2612.20547v1) | 将候选、核验和带范围的版本修订分开，保留未解决的冲突 | 对齐对象后再模拟更新，同时检查引文是否真能支持绑定 |
| [CertMem，§5.4 表 4](https://arxiv.org/html/2612.24625v1) | 固定抽取，在 FC-PO 上保留偏序和强制全序的错误回答率分别为 0.5%、14.6% | 同级来源保留争议，只交付各合理解释都一致的字段 |
| [TOKI，§4.5 图 5](https://arxiv.org/html/2606.06240v1) | 245 对回放未发现不一致，衡量的是裁决可复现性 | 回放一致性与语义正确性分列，分别固定生效时间和读取版本 |
| [Revision-Ready Memory，§6 表 3](https://arxiv.org/html/2612.16362v3) | 400 项合成表达式实验，选择器答案约 98% 正确，规则匹配约 65% | 改变计算前提，检查派生结果和保存的规则 |
| [DUNE，§5.2 表 3](https://arxiv.org/html/2612.03740v1) | DRM 三类任务，源事实更新和派生答案更新的宏平均分别为 84.8% 和 73.6% | 既检查直接改动，又检查依赖它的下游结论是否仍用旧值 |

## 联合验证

[短原件选择与交付复核](../algorithms/research.md#联合检索中的三个判断)将 01 与 05 的版本、日期和委派选择接到同一条检索路径。02 和 03 共享输出要求与事实限定的区分，04 核对原文区间。比较时先看同一策略在两个代码版本上的整对变化，再看同一版本中加入 02 或 03 的差异。一次搜索可能同时受到多个环节影响，不能把整组的提升归给单个算法。各项结果见[研究进展](progress.md)。

三轮验收分别对照同一原始版本。第二轮增加连续修订、具名转委托、日期交接和计价单位的核对。第三轮加入按标题保留整条原文、按对象配对两份材料、检查授权与受托决定能否同时成立。各批题的语言、条件和干扰项不同，不能把通过数直接相减。对 02 和 03 额外比较同版核心已答对的必要搜索点，检查是否有单侧从正确变为空。已见题只用于回归。

## 12 月 17 日新增实验

| 原理 | 相关工作 | 还需要验证的区别 |
| --- | --- | --- |
| [01 局部更新中的任务状态](../algorithms/1214-scope.md#task-state) | [WorkMem](https://arxiv.org/abs/2612.20547) · [Revision-Ready Memory](https://arxiv.org/abs/2612.16362) | 按当前字段返回可追溯片段，更改日期时保留前提 |
| [03.1 协同贡献](../algorithms/pair-utility.md) | [T²-Cache](https://arxiv.org/abs/2612.24730) · [DC-Bench](https://arxiv.org/abs/2612.01503) | 交叉遮挡两份证据，区分信息重复与实际退步，在留出任务复核组合选择 |
| [07 确定答案](../algorithms/certain-fields.md) | [CertMem](https://arxiv.org/abs/2612.24625) | 当前限同项目同字段的显式冲突，更一般的依赖和优先级仍待研究 |
| [08 来源独立性](../algorithms/source-lineage.md) | [LLM Memory After Source Revocation](https://arxiv.org/abs/2612.12564) | 显式原件及多级转发按字段撤回，未知同源与签发身份尚待验证 |
| [09 增量重算](../algorithms/incremental-state.md) | [Build on Recall](https://arxiv.org/abs/2612.21580) · [Revision-Ready Memory](https://arxiv.org/abs/2612.16362) | 按需复用核准的消息前缀，逐次对照重建，核对预订动作、耗时与额外空间 |

这些论文为本月预印本。新增实验只验证本地机制，未复现论文成绩。

## 横评中的检索对照

双字倒排检验短词覆盖，稠密候选检验不同表达间的相似度。加权倒数排名融合沿用 RRF 思路，不将不同通道的原始相似度当成同一量纲。核对来源后再重排，另做逐题禁值检查。原文、规则、模型与规则优先四组保持其他参数一致时，才可讨论抽取的增益。人工上界仅检验有正确证据时回答器能否给出正确选择。以上为工程对照，尚无独立留出题验证的收益结论。

## 其他实现

- [检索与排序](../algorithms/coding-memory.md)记录代码锚点、来源关系与候选排序。
- [诊断证据](../algorithms/diagnostic-evidence.md)把定位到代码和最终通过测试分别核算。
- [反馈与策略演进](../architecture/integrated-rsi.md)和[离线回放](../algorithms/offline-rsi.md)说明策略候选如何验证。

### 合成检索开发题

在项目目录执行 `python -m benchmarks.comparison.dev_replay` 可回放 120 道开发题。六类各 20 题，涵盖编号与路径、短词、同义改写、时间更正、多原件组合、无依据。首位命中要求首条属于目标之一，前五完整命中要求所有目标都出现。未标为目标的原件只计数量，不能直接认定与问题无关。按合成用户整组配对，模板跨用户复用，区间只描述这批开发题。

无依据判定只模拟部分字段和偏好。服务异常、未覆盖、冲突、无依据分开记录，未覆盖的题不进入误拒分母。模拟不改变交付内容，也没有生成回答。结果为本地代理，`official_score: null`。

### 原句直答对照

`python -m benchmarks.comparison.verify_round --values` 用六道合成开发题检查数字边界、数量等价、引文与原件配对和缺证拒答。两个预设共用当前评分规则与引文交付逻辑，不能从两者的分差推断规则升级带来的收益。

对 `python -m benchmarks.comparison.verify_round` 指定 `--direct`、`--transfer` 或 `--hard`，分别比较开发题、跨场景题和带相似干扰原件的问题。前两组适合观察原句复用是否减少生成调用，第三组交替放置正确与干扰材料，检查角色和属性混淆。按有答案题通过数、无答案题通过数、核验和回答次数、总 token 与各步骤合计耗时分别报告。模型调用次数不含 Embedding，原文直答仍需通过同一套值与来源检查。题量有限，不能代替正式留出验收。

`--review` 与 `--validation` 是两组另拟的复验题。每次只选一组。当前直答实验与旧核验共用核验提示词。输出 `summary` 按模式统计，有答案题分核验误拒和其余失败，缺证题单列拒答失败。核验放行后还要检查最终答案，放行率不能代替答对率。

### 答题前证据核验实验

`python -m benchmarks.comparison.verify_round` 使用新的开发题进行本机对照。核验模型只能看到问题和检索后的候选。程序检查引用序号、逐字引文与完整编号，按原始顺序只交付选中的来源。判为缺证且有同义键时允许补查一次，仍缺证或存在冲突则直接请求澄清。记录执行失败、无答案误答和有答案误拒时应分别计算。核验器与回答器使用相同的本机模型，结果只代表开发诊断。

01 至 06 的原始论文对照取自 2026 年 12 月 15 日的文献笔记。最新开发与独立验收分列在[研究进展](progress.md)。
