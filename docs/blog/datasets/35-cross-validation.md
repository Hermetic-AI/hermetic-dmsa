---
published: "2026-12-18"
verified: "2026-12-18"
summary: "掌握分层、分组、时间切分、嵌套验证和自助法的区别。"
sources:
  - benchmarks/coding/holdout_tasks.py
  - tests/test_coding_holdout.py
---

# 35 交叉验证与重采样｜怎样重复利用有限样本估计误差

**交叉验证（Cross-validation）通过轮换训练集和验证集，估计一套学习流程在新数据上的表现。** K 折交叉验证把数据分成 K 份，依次留出一份验证，其余部分训练。每条记录获得一次折外预测。

## 一、划分依据

| 方法 | 保持的结构 | 适用问题 |
| --- | --- | --- |
| 分层 K 折 | 各折的类别比例近似一致 | 类别稀少且样本独立 |
| 分组 K 折 | 同一实体的记录始终位于同一折 | 推广到未见实体 |
| 时间切分 | 用过去训练，用后续时间段验证 | 预测未来 |
| 留一法 | 每轮留出一个观察单位 | 样本较少且训练成本可控 |

先满足独立性和时间约束，再考虑比例平衡。每折的缺失值填补、标准化与特征选择都应仅用该折训练部分拟合。[交叉验证指南](https://scikit-learn.org/stable/modules/cross_validation.html)给出了各类切分的具体条件。

## 二、调参与估计分离

若用同一组折选择最佳参数并报告其最高分，结果容易偏高。[嵌套交叉验证](https://scikit-learn.org/stable/auto_examples/model_selection/plot_nested_cross_validation_iris.html)在内层选择配置，外层保留数据评价整套选择流程。每轮外层验证都要重新执行内层搜索。

## 三、重采样的边界

重复 K 折改变随机划分，观察结果对划分的敏感程度。各折训练集大量重叠，直接把所有折分数当独立观测会误判精度。自助法（Bootstrap）通过有放回抽样估计统计量的波动，存在组内相关时应按独立组重采样。

??? note "实现与复核"

    任务族互斥可以作为分组切分的约束。一次固定留出只形成一组划分。

    [holdout_tasks.py](../../../benchmarks/coding/holdout_tasks.py) · [test_coding_holdout.py](../../../tests/test_coding_holdout.py)

[上一篇 · 拟合与泛化能力](34-generalization.md) · [专栏导读](index.md) · [下一篇 · 学习范式与数据需求](36-learning.md)
