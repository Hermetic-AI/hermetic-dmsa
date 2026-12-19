---
published: "2026-12-18"
verified: "2026-12-18"
summary: "理解行组、列块、编码压缩、列投影与条件下推。"
sources:
  - benchmarks/memory_api/spec.py
  - tests/test_memory_api_judge.py
---

# 40 行式与列式存储｜存储布局如何影响读取成本

**行式存储把同一记录的字段放在一起，列式存储把同一字段的多个值集中排列。** 布局影响一次查询必须读取、解压和解析多少数据。

## 一、文件与内存

JSONL 以行为记录边界，便于追加、交换和逐条检查。[Parquet](https://parquet.apache.org/docs/concepts/) 是列式文件格式。文件按行组划分，每个行组内按列形成列块，列块再划分为页。[Arrow](https://arrow.apache.org/docs/format/Columnar.html) 定义了面向内存的列式布局，便于不同组件交换数组。读取 Parquet 后可以用 Arrow 表示解码结果。

## 二、减少读取量

| 技术 | 原理 | 局限 |
| --- | --- | --- |
| 列投影 | 仅读取所需列 | 需要整条记录时收益较小 |
| 条件下推 | 让读取层尽早处理过滤条件 | 只有统计信息足以排除数据时才能跳过相应块 |
| 字典编码 | 用短编号替代重复值 | 唯一值很多时字典也会膨胀 |
| 游程编码 | 保存连续相同值及其长度 | 对排列顺序敏感 |

## 三、内存映射

内存映射把文件区域映射到进程地址空间，访问时由操作系统按需调入页面。若数据仍需解压或转换类型，读取过程依然需要额外缓冲区。选择布局时应在典型查询上比较实际读取字节数、峰值内存与耗时。

??? note "实现与复核"

    当前 JSONL 读取路径先读取文本再分行。按行组织的文件也可能被程序整体载入内存。

    [spec.py](../../../benchmarks/memory_api/spec.py) · [test_memory_api_judge.py](../../../tests/test_memory_api_judge.py)

[上一篇 · 数据配比与课程学习](39-mixture.md) · [专栏导读](index.md) · [下一篇 · 大规模数据加载](41-loading.md)
