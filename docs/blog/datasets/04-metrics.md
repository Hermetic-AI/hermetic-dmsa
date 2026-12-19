---
published: "2026-12-18"
verified: "2026-12-18"
summary: "区分 Accuracy、Precision、Recall 和 F1，解释 Top-K、MRR、nDCG、指标汇总与零分母处理。"
sources:
  - benchmarks/coding/dataset.py
  - tests/test_coding_benchmark.py
  - benchmarks/memory_api/metrics.py
  - tests/test_memory_api_judge.py
  - docs/assets/retrieval-lesson.js
---

# 04 检索指标与评分｜精确率、召回率与排序质量

**评测指标（Metric）是按照明确的计算规则，将系统输出与参考标准之间的关系转化为数值的度量。** 选择指标时，首先要确定评测对象。分类关注预测是否正确，检索关注相关内容是否被找到，排序还要考虑相关内容出现在什么位置。

## 一、准确率、精确率与召回率

在二分类任务中，将关注的类别定义为正类，其余定义为负类。把预测与真实标签交叉统计，就得到**混淆矩阵（Confusion Matrix）**。

| 真实类别 | 预测为正 | 预测为负 |
| --- | --- | --- |
| 正类 | TP，真正例 | FN，假负例，即漏判 |
| 负类 | FP，假正例，即误判 | TN，真负例 |

由这四种结果可以计算以下指标。

| 指标 | 计算公式 | 衡量的内容 |
| --- | --- | --- |
| 准确率 Accuracy | (TP + TN) / (TP + TN + FP + FN) | 所有样本中预测正确的比例 |
| 精确率 Precision | TP / (TP + FP) | 预测为正的样本中，实际为正的比例 |
| 召回率 Recall | TP / (TP + FN) | 实际为正的样本中，被正确识别的比例 |
| F1 分数 | 2TP / (2TP + FP + FN) | 精确率和召回率的调和平均数 |

**准确率和精确率的区别在于分母。** 准确率统计全部样本，精确率只统计预测为正的样本。

类别严重不平衡时，即使系统几乎识别不出少数类，总体准确率也可能很高。误判代价高时，应重点关注精确率。漏判代价高时，应重点关注召回率。需要兼顾两者时，可以同时报告 F1 和两个原始指标。

## 二、检索任务中的 Top-K

检索系统会按照相关性给候选结果排序。**Top-K** 指排在前 K 位的结果，指标名称中的 `@K` 表示只评价这个范围。

假设每条查询都有明确的相关文档集合，返回结果按文档编号去重，并且取满 K 条。

| 指标 | 计算方式 | 适用目标 |
| --- | --- | --- |
| Precision@K | 前 K 条中的相关文档数 / K | 控制返回结果中的无关内容 |
| Recall@K | 前 K 条中的相关文档数 / 全部相关文档数 | 衡量证据覆盖程度 |
| Hit Rate@K | 前 K 条中至少命中一条相关文档的查询数 / 参与统计的查询数 | 衡量有多少查询能找到至少一条相关结果 |

Hit Rate 只要求一次命中。需要多份证据才能完成的任务，即使 Hit Rate 很高，仍有可能遗漏关键材料。

<details class="note">
    <summary>计算演示 · 调整 K 值查看精确率和召回率</summary>
    <p>假设五条候选记录中，只有第 1、3 条相关。固定顺序，改变返回数量。取前三条时，Precision@3 为 2/3，Recall@3 为 2/2，F1 为 4/5。</p>
    <div data-retrieval-lesson hidden>
    <label for="result-limit">返回数量 K（支持方向键调整）</label>
    <input type="range" id="result-limit" min="1" max="5" step="1" value="2">
    <ul>
    <li data-relevant>第 1 位<span></span></li>
    <li>第 2 位<span></span></li>
    <li data-relevant>第 3 位<span></span></li>
    <li>第 4 位<span></span></li>
    <li>第 5 位<span></span></li>
    </ul>
    <output for="result-limit" aria-live="polite"></output>
    </div>
</details>

## 三、排序指标 MRR 和 nDCG

精确率和召回率只看前 K 条包含了哪些结果。只要集合不变，内部顺序如何变化都不会影响这两个指标。排序质量需要单独衡量。

**MRR（Mean Reciprocal Rank，平均倒数排名）** 关注第一条相关结果的位置。对每个查询，首个相关结果排在第 r 位，该查询得分为 1/r。规定范围内没有命中时记为 0。对所有查询的得分求平均，即得到 MRR。

**nDCG（Normalized Discounted Cumulative Gain，归一化折损累计增益）** 同时考虑多条结果的相关程度和排名。相关程度越高、位置越靠前，对总分的贡献通常越大。

计算时，先按位置对每项相关性收益进行折算并求和，得到 DCG。再用理想排序在同一范围内得到的 IDCG 作分母，即 **nDCG@K = DCG@K / IDCG@K**。采用不同相关性等级或收益函数时，需在协议中明确规定。

MRR 适用于关注首条有效结果的任务。多条结果都有价值、相关程度又不相同时，nDCG 能体现更多排序信息。

## 四、指标的汇总与特殊情况

| 项目 | 处理原则 |
| --- | --- |
| 宏平均 Macro | 先按类别或查询分别计算，再等权平均。应注明平均单位 |
| 微平均 Micro | 先合并各项计数，再计算指标。计数较多的组影响更大 |
| 返回数量少于 K | 说明以 K 还是实际返回数为分母，比较时保持一致 |
| 无相关文档 | 召回率分母为零。预先规定处理方式，可单列正确返回空结果的比例 |
| 无返回结果 | 以实际返回数计算精确率时分母为零，需说明约定 |
| 运行失败 | 单独记录失败原因和数量，说明是否纳入总体成功率 |

一份可复核的报告应写清评测任务、样本数、K 值、相关性定义、汇总方式和异常处理。对于生成式系统，还需要单独评价答案的正确性与证据支持程度。检索命中只能证明相关材料出现在返回结果中。

??? note "实现与复核"

    [检索排序计算](../../../benchmarks/coding/dataset.py) 包含采用二元相关性的 nDCG 实现。[记忆接口指标](../../../benchmarks/memory_api/metrics.py) 和[指标测试](../../../tests/test_memory_api_judge.py) 区分逐题与逐次查询的分母，并测试未测状态。不同任务对零分母的处理可能不同。

[上一篇 · 数据划分与质量控制](03-splits.md) · [专栏导读](index.md) · [下一篇 · 评测基准与对照实验](05-memory.md)
