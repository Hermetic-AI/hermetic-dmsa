---
published: "2026-12-18"
verified: "2026-12-18"
summary: "理解胜率、Bradley–Terry、Elo、TrueSkill 与排名不确定性。"
sources:
  - benchmarks/coding/effectiveness.py
  - tests/test_coding_benchmark.py
---

# 44 排名模型与模型竞技场｜成对胜负怎样转化为排名

**成对比较（Pairwise Comparison）让两个系统在同一条件下接受判断，再用多次对决推断相对表现。** [模型竞技场](https://arxiv.org/abs/2403.04132)采用匿名比较收集偏好。这里测量的是特定任务和评价人群下的偏好。

## 一、从胜率到相对强度

若平局记半分，得分率为（胜场数＋0.5 × 平局数）除以有效对局数。对手强弱不同，原始得分率难以直接比较。Bradley–Terry 模型用每个系统的实数强度 θ 表示相对水平，在二元胜负下有

**P(A 胜 B) = 1 / (1 + exp(θᴮ − θᴬ))。**

所有强度同时加上一个常数不会改变概率，因此要固定参考点。缺少跨组对局时，无法仅凭组内胜负确定两组的相对位置。

## 二、更新与不确定性

Elo 根据实际得分和预期得分之差逐场调整等级分，更新幅度和对局顺序都会影响结果。[TrueSkill](https://www.microsoft.com/en-us/research/project/trueskill-ranking-system/)用概率分布表达技能和不确定性，可处理平局与团队结果。

## 三、排名能否复现

按独立题目重采样并重新拟合排名，可观察名次区间。Spearman 相关比较秩的变化，Kendall 系数关注成对次序的一致程度。整体相关很高时，头部几个系统仍可能频繁交换名次。应一并报告对局覆盖、平局规则和分组结果。

??? note "实现与复核"

    配对结果保留胜负与平局信息，可用于构造比较表。多系统能力估计还需独立拟合排名模型。

    [effectiveness.py](../../../benchmarks/coding/effectiveness.py) · [test_coding_benchmark.py](../../../tests/test_coding_benchmark.py)

[上一篇 · 评分函数与指标聚合](43-aggregation.md) · [专栏导读](index.md) · [下一篇 · 元评测与裁判校准](45-meta-evaluation.md)
