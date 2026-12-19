---
published: "2026-12-18"
verified: "2026-12-18"
summary: "理解分词算法、聊天模板、截断、填充和两类掩码。"
sources:
  - benchmarks/memory_api/gold_models.py
  - tests/test_memory_api_judge.py
---

# 38 词元化与数据编码｜从原始文本到损失计算

**词元化（Tokenization）把文本拆分为词表中的基本单元，再映射为整数编号。** 词元可以对应字节、字符、词的一部分或完整词。相同文本在不同词表中的词元数可能不同。

## 一、子词算法

| 方法 | 构建词表的基本思路 |
| --- | --- |
| BPE | 反复合并高频相邻单元 |
| WordPiece | 常见训练解释按相邻组合相对各组成部分的关联强度选取候选 |
| Unigram | 从较大的候选词表逐步删减对语料似然影响较小的单元 |

SentencePiece 是支持多种算法的分词工具，可直接处理原始句子。比较[分词方法](https://huggingface.co/docs/transformers/tokenizer_summary)时，还要检查 Unicode 规范化、空白处理和特殊标记。

## 二、对话编码

[聊天模板](https://huggingface.co/docs/transformers/chat_templating)把角色和消息序列化为模型训练时约定的文本或标记序列。重复添加起始标记、遗漏轮次结束标记都会改变输入。长度检查应在应用模板后执行。

## 三、可见范围和监督范围

注意力掩码限制当前位置可读取哪些位置。损失掩码决定哪些目标参与参数更新。仅训练回答时，问题可以作为可见上下文，同时不计入预测损失。

批处理通常用填充对齐长度，填充位置应从有效目标中排除。截断会真实删除内容，应统计目标完全消失的样本比例，并抽查首尾轮次与工具调用是否仍能配对。

??? note "实现与复核"

    评测中的长度约束需要配套计数规则。标准答案中的预算字段无法单独确定训练分词器。

    [gold_models.py](../../../benchmarks/memory_api/gold_models.py) · [test_memory_api_judge.py](../../../tests/test_memory_api_judge.py)

[上一篇 · 大模型训练数据结构](37-training-data.md) · [专栏导读](index.md) · [下一篇 · 数据配比与课程学习](39-mixture.md)
