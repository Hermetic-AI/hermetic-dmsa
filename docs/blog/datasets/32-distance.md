---
published: "2026-12-18"
verified: "2026-12-18"
summary: "区分样本相似度、概率散度和考虑取值间距的分布距离。"
sources:
  - benchmarks/coding/dataset.py
  - tests/test_coding_benchmark.py
---

# 32 数据分布的相似性与距离｜怎样量化两批数据的差异

**分布距离衡量两个概率分布在给定表示下的差异。** 比较前应固定观察单位、特征提取方式和类别集合。比较连续变量的直方图时，两侧还应使用相同的分箱边界。

## 一、比较对象

余弦相似度比较两个非零向量的方向，Jaccard 系数衡量集合交集占并集的比例。两者都可以用于查找近似样本。即使每条记录都能找到相似项，两批数据中各类记录所占的比例仍可能相差很大。

## 二、常用度量

| 方法 | 衡量的差异 | 使用条件 |
| --- | --- | --- |
| 总变差距离 | 任一事件的概率差绝对值的上确界 | 离散情形等于各项概率绝对差之和的一半 |
| KL 散度 | 用 Q 编码来自 P 的数据所增加的平均信息量 | 有方向，P 有质量而 Q 为零的类别会使结果无穷大 |
| JS 散度 | 两个分布分别相对其等权混合分布的 KL 散度均值 | 对称且有界，平方根是距离 |
| 一阶 Wasserstein 距离 | 将一个分布变为另一个分布的最小平均搬运成本 | 需定义取值间的距离并保证一阶矩有限 |

[SciPy 的 Jensen–Shannon 接口](https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.distance.jensenshannon.html)返回平方根。跨工具比较时还要统一对数底数。

## 三、判断差异是否异常

高维数据可用最大均值差异（MMD）比较两组样本在核函数指定的特征空间中的均值。结果依赖核与参数。可从同一时期独立抽取多组样本，建立正常波动范围，再结合分组性能判断分布变化的影响。

??? note "实现与复核"

    清单校验能保证字段符合约定。比较分布还需另行确定统计单位、特征与距离。

    [dataset.py](../../../benchmarks/coding/dataset.py) · [test_coding_benchmark.py](../../../tests/test_coding_benchmark.py)

[上一篇 · 信息熵与信息增益](31-entropy.md) · [专栏导读](index.md) · [下一篇 · 数据价值与样本选择](33-valuation.md)
