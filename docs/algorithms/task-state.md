# 01.1 当前任务状态

**Effective Task State**

**一句话里可以同时有过期的安排和仍然生效的要求。**

## 两张通知

| 顺序 | 你收到的话 |
| --- | --- |
| 第一张 | 星帆项目周五发布，必须先通过回归测试。 |
| 第二张 | 星帆项目的发布日改成周三，其他要求不变。 |

你在周三早上接手。现在可以直接发布吗？先用手遮住第一张通知，试着只凭第二张填一遍清单。

只看最新消息，能定下周三，却不知道要先做什么。把两份通知原样交给接班人，又会留下两个发布日期。

<figure style="margin:1.5em 0"><div style="display:flex;flex-wrap:wrap;gap:12px"><div style="flex:1 1 145px;background:#e6effc;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>只改日期</strong><br>周五被替换成周三</div><div style="flex:1 1 145px;background:#def6ee;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>保留条件</strong><br>回归测试仍是前提</div></div><figcaption>同样两张通知，分开看每一项。</figcaption></figure>

## 每次只改一个条件

直接这样写，哪里会出错？

```python
latest = records[-1]
```

| 变化 | 直觉的漏洞 | 更稳妥的做法 |
| --- | --- | --- |
| 整条覆盖 | 丢掉回归测试 | 只替换明确更正的字段 |
| 同名近邻 | 云帆的周一也混进来 | 按项目名隔离 |
| 回看改期前 | 拿今天的日期回答昨天 | 在指定写入版本停止回放 |

## 教学原型

下面的教学原型省略了权限核对和输入检查，只展示关键判断。

```python
for event in records:
    if event.revision <= known:
        for field in event.changed_fields:
            state[field] = (event.value(field), event.source)
```

## 在记忆系统中的位置

<figure style="margin:1.5em 0"><div style="display:flex;flex-wrap:wrap;gap:12px"><div style="flex:1 1 145px;background:#e6effc;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>Add · 写入</strong><br>保存原句与次序</div><div style="flex:1 1 145px;background:#def6ee;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>Search · 查找</strong><br>按项目恢复字段</div><div style="flex:1 1 145px;background:#fff0d6;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>交付</strong><br>返回值与原文位置</div></div><figcaption>每一步都保留来源，便于回看。</figcaption></figure>

## 现状与研究边界

本地实验已经能在星帆这组记录上返回“周三”和“通过回归测试”，每项都能查到原句中的位置。回到改期前的版本，日期仍是周五。只问日期可以单独交付。问整份清单却只给一项空间，系统会报告放不下，避免漏掉条件。

这需要主动选择任务状态读取。首版面向写明项目名的中文通知，按写入版本回看。它不会自动推断“刚才那个项目”指谁，也无法证明测试真的已经通过。没有独立新题成绩。

WorkMem 把工作记录和持续有效的要求分开。Revision-Ready Memory 研究前提变化后还需要哪些信息才能重新计算。

在一句话含有多条规则时，能否只撤销其中一项？在只允许交付一条依据时，怎样让接班人知道还缺什么？

普通检索找到两张通知。

按字段更新留下周三和测试要求。

真正的考验是下次再改一项时，其他条件仍然正确。
