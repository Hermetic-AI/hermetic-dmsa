---
published: "2026-12-18"
verified: "2026-12-18"
summary: "区分总效应、中介路径、交互效应和 Shapley 贡献分摊。"
sources:
  - benchmarks/memory_api/factors.py
  - benchmarks/coding/effectiveness.py
  - tests/test_coding_benchmark.py
---

# 48 因果效应与贡献分解｜组件贡献为什么不能直接相加

**贡献分解研究总体变化怎样分配给不同路径或组件。** 要先区分两个问题。一是变化通过什么机制发生，二是多个组件共同产生的收益如何分摊。

## 一、路径与中介

总效应比较完整干预与对照。若把中介变量固定在同一指定水平，再改变干预，得到该水平下的受控直接效应。研究经中介传递的间接效应，还要定义中介在不同干预下应取的状态。

[中介分析](https://pmc.ncbi.nlm.nih.gov/articles/PMC10368791/)需要额外的识别假设。即使组件开关随机分配，中介与结果之间仍可能存在混杂。简单比较加入中介前后的回归系数，通常不足以识别传导路径。

## 二、交互效应

让 A、B 两个组件分别处于开或关的状态。用 S₁₀ 表示仅启用 A 的平均分，S₀₁ 表示仅启用 B，S₁₁ 表示同时启用，S₀₀ 表示均关闭。在加法尺度上，交互量为

**I = (S₁₁ − S₀₁) − (S₁₀ − S₀₀)。**

它比较了 B 开启与关闭时 A 的收益。若 I 不为零，单独启用两个组件的增量之和就无法还原联合收益。估计时应对相同题目计算差分并报告区间。

## 三、分摊规则

Shapley 值对组件在不同加入顺序下的边际贡献取平均，将总增量分完。结果依赖基线、效用函数和允许的组件组合。若某些组合根本无法运行，应说明如何定义这些组合的价值，避免把分摊数值解释为独立的因果机制。

??? note "实现与复核"

    单因素和配对比较可支持局部消融。估计两个组件的交互还需要覆盖四种组合。

    [factors.py](../../../benchmarks/memory_api/factors.py) · [effectiveness.py](../../../benchmarks/coding/effectiveness.py) · [test_coding_benchmark.py](../../../tests/test_coding_benchmark.py)

[上一篇 · 因果推断基础](47-causality.md) · [专栏导读](index.md) · [下一篇 · 基准饱和与能力边界](49-saturation.md)
