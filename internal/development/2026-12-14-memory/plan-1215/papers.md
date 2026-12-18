# 23 篇本地论文怎样改变 DMSA 的开发计划

[返回主计划](../1215创新完善与开发计划.md) · [本地论文库](../../../../../paper-kb/README.md) · 2026-12-15 目录快照

以实际笔记、PDF 和提取文本核对，按 arXiv 编号去重得到 23 篇，对应 27 个方向关联。01 至 06 分别关联 6、5、4、5、3、4 篇。TOKI、STALE、StaleBench 横跨多个方向。库内总索引仍待更新。笔记的“读完”是文件中的状态，豆包整理仍在继续。这里结合笔记和抽查的原文提出实验，未独立复现论文，也没有用论文报告的成绩当作 DMSA 的成绩。

## 建议先读哪几组

- **01 和 05** 先读 TOKI 与 StateGraph，分清修改发生的时间、什么时候知道修改、哪些下游结论应该跟着变。写入侧的基本正确性优先于复杂推理。
- **02、03 和 04** 先读 The Right Memory in the Wrong Context、Scoring a Set、FullCite，分别验证能不能用、是否成套、引用是否精确。
- **06** 先读 StaleBench 和 CheckList。把“第一条对、列表里还有过期项”和“题目本身自相矛盾”分开。
- **新方向** 07 先与可采纳性核验和主动检索对比，08 先与 StateGraph 的替代支持机制对比，09 先与 When Evidence Changes 的按来源过滤重读对比。

## 逐篇对照

标题链接到本地笔记。第三列概括可借鉴的已有工作，末列是本项目拟做的验证。

| 当前方向 | 论文与来源 | 已有工作 | 对 DMSA 的具体要求 |
|---|---|---|---|
| 01 | [HabitusMem: Belief Memory over Evolving User Preferences for LLM Agents](../../../../../paper-kb/notes/habitusmem.md) · [PDF](../../../../../paper-kb/papers/habitusmem_2611.25855.pdf) · [原文文本](../../../../../paper-kb/papers/text/habitusmem_2611.25855.txt) | 偏好主张要带证据、范围与状态 | 固定同一组写入，比较强规则与可选提案。既测该改的偏好，也测相邻范围被误改。 |
| 01 | [Memory-Based Model Editing at Scale (SERAC)](../../../../../paper-kb/notes/serac.md) · [PDF](../../../../../paper-kb/papers/serac_2206.06520.pdf) · [原文文本](../../../../../paper-kb/papers/text/serac_2206.06520.txt) | 编辑的局部性和作用域判断 | 01 只改库内关系。分别测同义问法仍命中、近邻实体不受影响。 |
| 01、05 | [TOKI: A Bitemporal Operator Algebra for Contradiction Resolution in LLM-Agent Persistent Memory](../../../../../paper-kb/notes/toki.md) · [PDF](../../../../../paper-kb/papers/toki_2606.06240.pdf) · [原文文本](../../../../../paper-kb/papers/text/toki_2606.06240.txt) | 双时间冲突算子与并发前置条件 | 迟到更正、未来生效、并发写入与历史读取交叉，核对快照。双时间本身已有前例。 |
| 01 | [CAVE-Mem: Boundary-Aware Experience Validation for Memory Search](../../../../../paper-kb/notes/cave-mem.md) · [PDF](../../../../../paper-kb/papers/cave-mem_2610.00238.pdf) · [原文文本](../../../../../paper-kb/papers/text/cave-mem_2610.00238.txt) | 历史经验的适用性检查 | 不假设能观察任务成败。先比较仅按相似度、显式范围匹配、保守未决三组。 |
| 01、06 | [STALE: Can LLM Agents Know When Their Memories Are No Longer Valid?](../../../../../paper-kb/notes/stale.md) · [PDF](../../../../../paper-kb/papers/stale_2605.06527.pdf) · [原文文本](../../../../../paper-kb/papers/text/stale_2605.06527.txt) | 隐式冲突和写入阶段的处置 | 显式替换、隐式变化、只有暗示三类分开。后两类要同时测错撤和漏撤。 |
| 01、02、06 | [StaleBench: Isolating Stale Retrieval in Agent Memory, and Pricing the Fix](../../../../../paper-kb/notes/stalebench.md) · [PDF](../../../../../paper-kb/papers/stalebench_2611.19752.pdf) · [原文文本](../../../../../paper-kb/papers/text/stalebench_2611.19752.txt) | 同一事实的新旧版本与整列过期暴露 | 固定首条正确，向后 K 条加入过期值。记录整列污染和读写两端成本。 |
| 02 | [Active Retrieval Augmented Generation (FLARE)](../../../../../paper-kb/notes/flare.md) · [PDF](../../../../../paper-kb/papers/flare_2305.06983.pdf) · [原文文本](../../../../../paper-kb/papers/text/flare_2305.06983.txt) | 按生成置信度触发后续检索 | DMSA 拿不到生成概率，用缺引用、修订缺口触发。与等读取量加宽召回比较。 |
| 02 | [Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection](../../../../../paper-kb/notes/self-rag.md) · [PDF](../../../../../paper-kb/papers/self-rag_2310.11511.pdf) · [原文文本](../../../../../paper-kb/papers/text/self-rag_2310.11511.txt) | 检索时机与证据支持分开判断 | 把触发、命中、交付、改对拆开计数。只凭触发率不能判成功。 |
| 02 | [When Retrieval Is Not Enough: Obsolete Facts in Agent Memory](../../../../../paper-kb/notes/when-retrieval-not-enough.md) · [PDF](../../../../../paper-kb/papers/when-retrieval-not-enough_2610.36308.pdf) · [原文文本](../../../../../paper-kb/papers/text/when-retrieval-not-enough_2610.36308.txt) | 当前值命中时旧值仍会干扰 | 保留同一条正确证据，分别混入旧版本和等长无关项，比较整列。不能据此推断宿主最终行为。 |
| 02 | [The Right Memory in the Wrong Context: Verifying Retrieval Admissibility in Long-Term Agent Memory](../../../../../paper-kb/notes/right-memory-wrong-context.md) · [PDF](../../../../../paper-kb/papers/right-memory-wrong-context_2610.07309.pdf) · [原文文本](../../../../../paper-kb/papers/text/right-memory-wrong-context_2610.07309.txt) | 相关、可采纳、未解决、实际暴露分开 | 同样的候选前缀上区分无权、条件未决、确实失效。07 再测何时一次查证能消除未决。 |
| 03 | [HotpotQA: A Dataset for Diverse, Explainable Multi-hop Question Answering](../../../../../paper-kb/notes/hotpotqa.md) · [PDF](../../../../../paper-kb/papers/hotpotqa_1809.09600.pdf) · [原文文本](../../../../../paper-kb/papers/text/hotpotqa_1809.09600.txt) | 多跳问题有句级支持标注 | 给结论写最小依据组，替换桥接前提或撤掉其中一条。对比词命中与完整交付。 |
| 03 | [Shifting from Ranking to Set Selection for Retrieval Augmented Generation](../../../../../paper-kb/notes/set-selection-rag.md) · [PDF](../../../../../paper-kb/papers/set-selection-rag_2507.06838.pdf) · [原文文本](../../../../../paper-kb/papers/text/set-selection-rag_2507.06838.txt) | 按问题需求选择段落集合 | 比较相关度排序、需求覆盖和带时间与完整性约束的集合选择。 |
| 03 | [Scoring a Set, Not Summing Passage Scores: Effective and Efficient Set Retrieval](../../../../../paper-kb/notes/scoring-a-set.md) · [PDF](../../../../../paper-kb/papers/scoring-a-set_2607.05712.pdf) · [原文文本](../../../../../paper-kb/papers/text/scoring-a-set_2607.05712.txt) | 证据组可以整体提案与计分 | 小池枚举提供可行性参考。测同一预算内整组重排与真实渲染后完整率的差距。 |
| 03 | [Retrieving Complementary Evidence for Multi-Hop RAG with Semantic Gain Graphs (SG^2RAG)](../../../../../paper-kb/notes/semantic-gain-graphs.md) · [PDF](../../../../../paper-kb/papers/semantic-gain-graphs_2610.15285.pdf) · [原文文本](../../../../../paper-kb/papers/text/semantic-gain-graphs_2610.15285.txt) | 利用互补关系召回新证据 | 先用显式引用和缺失前提构图。若再做语义增益图，必须计入离线建图与更新费用。 |
| 04 | [Enabling Large Language Models to Generate Text with Citations (ALCE)](../../../../../paper-kb/notes/alce.md) · [PDF](../../../../../paper-kb/papers/alce_2305.14627.pdf) · [原文文本](../../../../../paper-kb/papers/text/alce_2305.14627.txt) | 答案正确和引用质量分别判 | 没有外部答案时只评可见文本、来源、证据充分性。独立人工核对一批引用。 |
| 04 | [Explicit Evidence Grounding via Structured Inline Citation Generation (FullCite)](../../../../../paper-kb/notes/fullcite.md) · [PDF](../../../../../paper-kb/papers/fullcite_2606.07130.pdf) · [原文文本](../../../../../paper-kb/papers/text/fullcite_2606.07130.txt) | 文档级与原文区间级定位有差别 | 原件 ID 正确但跨年取错应判失败，另测源版本、区间和逐字匹配。 |
| 04 | [Are Finer Citations Always Better? Rethinking Granularity for Attributed Generation](../../../../../paper-kb/notes/finer-citations.md) · [PDF](../../../../../paper-kb/papers/finer-citations_2604.01432.pdf) · [原文文本](../../../../../paper-kb/papers/text/finer-citations_2604.01432.txt) | 引用粒度与证据总长度要拆开 | 在相同字符预算下比句、段、跨片窗口，记录丢失“除外”和标题的比例。 |
| 04 | [RECOMP: Improving Retrieval-Augmented LMs with Compression and Selective Augmentation](../../../../../paper-kb/notes/recomp.md) · [PDF](../../../../../paper-kb/papers/recomp_2310.04408.pdf) · [原文文本](../../../../../paper-kb/papers/text/recomp_2310.04408.txt) | 压缩与选择性不交付 | 抽取片段与全文对照，检验无充分证据时能否安全留空。生成摘要只作离线对照。 |
| 04 | [ContextSniper: AntTrail's Token-Efficient Code Memory for Repository-Level Program Repair](../../../../../paper-kb/notes/contextsniper.md) · [PDF](../../../../../paper-kb/papers/contextsniper_2607.01916.pdf) · [原文文本](../../../../../paper-kb/papers/text/contextsniper_2607.01916.txt) | 代码任务中的意图相关裁剪 | 只用请求与存量文本，加入无代码的合同和日常问答。单列字符节省与限制语丢失。 |
| 05 | [A State Change Is Local, Its Consequences Are Not: Dependency-Aware State Revision for Long-Term Agent Memory](../../../../../paper-kb/notes/state-change-local.md) · [PDF](../../../../../paper-kb/papers/state-change-local_2611.02912.pdf) · [原文文本](../../../../../paper-kb/papers/text/state-change-local_2611.02912.txt) | StateGraph 的依赖级联与独立替代支持 | 撤销一根后换组、同根转述、无根环及历史回看。08 再测根之间的独立性不明确时怎样保守判断。 |
| 05 | [When Evidence Changes: Evaluating Memory Repair and Re-reading in Language-Model Agents](../../../../../paper-kb/notes/when-evidence-changes.md) · [PDF](../../../../../paper-kb/papers/when-evidence-changes_2610.03902.pdf) · [原文文本](../../../../../paper-kb/papers/text/when-evidence-changes_2610.03902.txt) | 维护记忆需要与按来源过滤重读比较 | 09 直接加入只重读获准原件的强基线，计全周期写入、更新、重用、重建及首次读取。 |
| 06 | [Beyond Accuracy: Behavioral Testing of NLP Models with CheckList](../../../../../paper-kb/notes/checklist.md) · [PDF](../../../../../paper-kb/papers/checklist_2005.04118.pdf) · [原文文本](../../../../../paper-kb/papers/text/checklist_2005.04118.txt) | 最小功能、不变性和方向性测试 | 将每个缺陷变成单因素问题对。先检查两侧是否真正只改变一个因素，再看结果。 |
| 06 | [LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory](../../../../../paper-kb/notes/longmemeval.md) · [PDF](../../../../../paper-kb/papers/longmemeval_2410.10813.pdf) · [原文文本](../../../../../paper-kb/papers/text/longmemeval_2410.10813.txt) | 长期多轮、更新、时间与拒答 | 会话长度与干扰量分档，拆分写入、召回、最终交付。只给双接口能测到的分数。 |

## 怎样利用后续豆包分析

每次增量按论文编号和版本合并。先核对作者实际主张，给出原文页码、章节或表号。把论文做了什么、笔记作者的解释、DMSA 的新假设分成三列。原文和笔记冲突时保留争议，用原文校正计划，不改冻结的旧成绩。

| 候选 | 下一轮应补查的检索词 | 如果已有相同机制，怎么处理 |
|---|---|---|
| 07 稳定答案与最少补查 | certain answers, consistent query answering, possible worlds, budgeted active diagnosis, value of information | 若已有相同解释集与最小查证选择，缩到“版本权限一致且最终可交付”的约束增量，先跑等价基线 |
| 08 来源独立性 | source dependence, copy detection, data provenance, truth discovery, correlated evidence | 若已有可复用估计器，优先比较撤销、未知来源和依赖组共享根，不另造相似评分 |
| 09 维护策略 | incremental view maintenance, adaptive materialization, lazy invalidation, repair versus re-reading | 若固定阈值或来源过滤重读已足够快，停止算法开发，保留性能基线 |

建议文献 Agent 提交一行一个主张的增量表，字段为编号及版本、定位、输入假设、是否要求宿主或模型、最强对照、反例、与当前代码差异、是否改变优先级。未读到足以核实的原文时标成待核。论文中的受控结论只适用于其任务与资源条件。此清单用于研究选型，尚不能支持首创、专利性或领先性判断。
