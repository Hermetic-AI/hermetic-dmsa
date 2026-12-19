---
published: "2026-12-18"
verified: "2026-12-18"
summary: "解释人工标注、弱监督与金标准的关系，区分直接一致率、Kappa 和 Krippendorff’s Alpha。"
sources:
  - benchmarks/memory_api/gold_models.py
  - tests/test_memory_api_judge.py
---

# 07 数据标注与金标准｜标注规则、一致性与仲裁

**数据标注（Annotation）是依据任务定义，为原始材料补充目标结果、判定理由或证据的过程。金标准（Gold Standard）是经过规定的质量控制程序、可作为评分依据的参考标注。**

标注方式、审核状态和可信度是三个不同维度。人工编写的答案可能存在歧义，自动产生的确定性计算结果也可以经过独立校验成为金标准。

## 一、标注规范的组成

| 内容 | 需要规定的事项 |
| --- | --- |
| 标注单位 | 对整条样本、某段文字、某个实体还是某次操作作判断 |
| 标签体系 | 类别定义、上下级关系、是否互斥、是否允许多选 |
| 判定依据 | 可查阅的材料、证据位置及时间边界 |
| 例外条件 | 证据不足、材料冲突、问题无效时如何处理 |
| 质量记录 | 规则版本、独立判断、仲裁结果与修改原因 |

分类任务可以使用单个标签。开放式问答更适合分别标记必需事实、可接受的替代表达和明确错误。只保存一段参考措辞，容易把表达差异误判为事实错误。

## 二、标注来源与审核流程

弱监督（Weak Supervision）利用规则、已有分类或模型推断产生训练信号。人在回路（Human-in-the-loop）指在自动化流程中安排人工判断，例如优先复核低置信度或规则冲突的记录。只复核困难项时，得到的错误率不能直接代表全量数据。

一套可复查的流程包括试标、修订指南、独立标注、分歧仲裁和抽样复检。**一致性应使用仲裁前的独立判断计算。** 仲裁结果用来形成最终参考答案，原始分歧则保留用于改进规则。

## 三、标注一致性指标

| 指标 | 计算思想 | 使用条件 |
| --- | --- | --- |
| 直接一致率 | 判断相同的项目数除以共同标注项目数 | 直观，类别高度失衡时可能偏高 |
| [Cohen’s κ](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.cohen_kappa_score.html) | 根据两名标注者各自的标签比例估计偶然一致 | 两名标注者，类别有顺序时可预先定义权重 |
| [Fleiss’ κ](https://www.statsmodels.org/stable/generated/statsmodels.stats.inter_rater.fleiss_kappa.html) | 根据多个判断的类别计数估计一致性 | 经典形式要求每项有相同数量的评分 |
| [Krippendorff’s α](https://aclanthology.org/2024.cl-3.1.pdf#page=13) | 比较实际分歧与期望分歧 | 可处理不同数量的有效标注，须按测量尺度选择分歧函数 |

Cohen’s κ = (观察一致率 − 期望一致率) / (1 − 期望一致率)。期望一致率等于 1 时，这个式子没有定义。解释结果时应同时报告样本数、标签分布和主要分歧类别，避免机械套用固定合格线。

## 四、一致性与正确性的区别

标注者遵循同一条错误规则时，一致性仍可能很高。确认正确性还需要用独立证据复核，或由具备相应知识的人员审查。若分歧来自任务本身允许多个结果，可保留可接受答案集合或判断分布。

??? note "实现与复核"

    `ProbeGold` 将必需证据、可选内容、禁止值和允许为空分开定义。`test_optional_group_is_recorded_not_required` 核对缺少可选内容时的行为。

    [gold_models.py](../../../benchmarks/memory_api/gold_models.py) · [test_memory_api_judge.py](../../../tests/test_memory_api_judge.py)

[上一篇 · 数据采集与采样方法](06-sampling.md) · [专栏导读](index.md) · [下一篇 · 合成数据生成](08-synthesis.md)
