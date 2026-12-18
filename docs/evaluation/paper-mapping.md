# 记忆研究与代码映射：六个方向的相关工作

同一份证据可以在三个地方出错。它可能早已过期，可能缺了一段前提，也可能在最后摘录时被切掉。本轮还把原文交付要求与查询条件分开检查，分别统计范围误拒、必要原件缺失、旧值混入和正确留空。当前候选还会核对原授权、交接双方及签字人，并按原件编号记录第一次丢失与最终交付。成组原件核对由多个开关共享。单独检查只说明规则在给定材料上的表现，系统效果以同题比较为准。论文提供对照思路，表里的验证结果以[本项目实测](progress.md)为准。

| 方向与项目实现 | 相关工作 | 可检查的差别 |
| --- | --- | --- |
| [01 条件化局部更新](../algorithms/1214-scope.md) | [SERAC](https://arxiv.org/abs/2206.06520) · [TOKI](https://arxiv.org/abs/2606.06240) | 更正只覆盖限定范围。补录旧事实时，分开检查生效日和已知版本。 |
| [02 库内证据复查](../algorithms/1214-recheck.md) | [FLARE](https://arxiv.org/abs/2305.06983) · [Self-RAG](https://arxiv.org/abs/2310.11511) | 依据首轮线索决定是否在库内只读补查。保持过滤条件和读取行数相同再比较。 |
| [03 完整证据组合](../algorithms/1214-sets.md) | [HotpotQA](https://arxiv.org/abs/1809.09600) · [Scoring a Set](https://arxiv.org/abs/2607.05712) | 同样的材料和预算下，核实多条前提能否一起交付。 |
| [04 原始证据定位](../algorithms/1214-span.md) | [ALCE](https://arxiv.org/abs/2305.14627) · [FullCite](https://arxiv.org/abs/2606.07130) | 将引文逐字放回原件，检查版本、位置、条件和例外。 |
| [05 失效传播](../algorithms/1214-state.md) | [TOKI](https://arxiv.org/abs/2606.06240) · [When Evidence Changes](https://arxiv.org/abs/2610.03902) | 一条支持路径失效后，检查其他完整路径和历史查询。 |
| [06 反事实评测](../algorithms/1214-eval.md) | [CheckList](https://arxiv.org/abs/2005.04118) · [LongMemEval](https://arxiv.org/abs/2410.10813) | 比较两侧原文和取值变化，先验证评分规则可满足。 |

## 联合验证

[短原件选择与交付复核](../algorithms/research.md#联合检索中的三个判断)将 01 与 05 的版本、日期和委派选择接到同一条检索路径。02 和 03 共享输出要求与事实限定的区分，04 核对原文区间。比较时先看同一策略在两个代码版本上的整对变化，再看同一版本中加入 02 或 03 的差异。一次搜索可能同时受到多个环节影响，不能把整组的提升归给单个算法。各项结果见[研究进展](progress.md)。

三轮验收分别对照同一原始版本。第二轮增加连续修订、具名转委托、日期交接和计价单位的核对。第三轮加入按标题保留整条原文、按对象配对两份材料、检查授权与受托决定能否同时成立。各批题的语言、条件和干扰项不同，不能把通过数直接相减。对 02 和 03 额外比较同版核心已答对的必要搜索点，检查是否有单侧从正确变为空。已见题只用于回归。

## 12 月 17 日新增实验

| 原理 | 相关工作 | 还需要验证的区别 |
| --- | --- | --- |
| [01.1 当前任务状态](../algorithms/task-state.md) | [WorkMem](https://arxiv.org/abs/2612.20547) · [Revision-Ready Memory](https://arxiv.org/abs/2612.16362) | 按当前字段返回可追溯片段，更改日期时保留前提 |
| [03.1 协同贡献](../algorithms/pair-utility.md) | [T²-Cache](https://arxiv.org/abs/2612.24730) · [DC-Bench](https://arxiv.org/abs/2612.01503) | 交叉遮挡两份证据，区分信息重复与实际退步，在留出任务复核组合选择 |
| [07 确定答案](../algorithms/certain-fields.md) | [CertMem](https://arxiv.org/abs/2612.24625) | 当前限同项目同字段的显式冲突，更一般的依赖和优先级仍待研究 |
| [08 来源独立性](../algorithms/source-lineage.md) | [LLM Memory After Source Revocation](https://arxiv.org/abs/2612.12564) | 显式原件及多级转发按字段撤回，未知同源与签发身份尚待验证 |
| [09 增量重算](../algorithms/incremental-state.md) | [Build on Recall](https://arxiv.org/abs/2612.21580) · [Revision-Ready Memory](https://arxiv.org/abs/2612.16362) | 按需复用核准的消息前缀，逐次对照重建，核对预订动作、耗时与额外空间 |

这些论文为本月预印本。新增实验只验证本地机制，未复现论文成绩。

## 其他实现

- [检索与排序](../algorithms/coding-memory.md)记录代码锚点、来源关系与候选排序。
- [诊断证据](../algorithms/diagnostic-evidence.md)把定位到代码和最终通过测试分别核算。
- [反馈与策略演进](../architecture/integrated-rsi.md)和[离线回放](../algorithms/offline-rsi.md)说明策略候选如何验证。

01 至 06 的原始论文对照取自 2026 年 12 月 15 日的文献笔记。最新开发与独立验收分列在[研究进展](progress.md)。
