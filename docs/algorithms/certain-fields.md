# 07 冲突中的确定答案

**Certain Answers under Conflicting Evidence**

**两个人说的日期对不上，也可能都明确要求先做测试。**

## 两张通知

| 顺序 | 你收到的话 |
| --- | --- |
| 第一张 | 星帆项目周三发布，必须先通过回归测试。 |
| 第二张 | 星帆项目周四发布，必须先通过回归测试。 |

你要安排明天的工作。先把自己敢写进日历的事和敢交给测试同事的事分开。

两份通知都没有说自己取代另一份。按到达顺序选周四，换个转发顺序答案就变了。两份都扔掉，又会错过确定的测试要求。

<figure style="margin:1.5em 0"><div style="display:flex;flex-wrap:wrap;gap:12px"><div style="flex:1 1 145px;background:#e6effc;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>日期不同</strong><br>周三和周四都待核实</div><div style="flex:1 1 145px;background:#def6ee;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>要求一致</strong><br>先通过回归测试</div></div><figcaption>同样两张通知，分开看每一项。</figcaption></figure>

## 每次只改一个条件

直接这样写，哪里会出错？

```python
answer = notices[-1].day
```

| 变化 | 直觉的漏洞 | 更稳妥的做法 |
| --- | --- | --- |
| 换一下到达顺序 | 晚到的就成了定案 | 普通陈述并列保留 |
| 只问测试 | 被日期争议挡住 | 只核对所问字段 |
| 补一份明确更正 | 继续把旧日期算进来 | 从明确修订开始新一轮判断 |

## 教学原型

下面的教学原型省略了权限核对和输入检查，只展示关键判断。

```python
for field in requested:
    values = supported_values(field)
    if len(values) == 1:
        deliver(field, values)
    elif len(values) > 1:
        ask_to_check(field)
```

## 在记忆系统中的位置

<figure style="margin:1.5em 0"><div style="display:flex;flex-wrap:wrap;gap:12px"><div style="flex:1 1 145px;background:#e6effc;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>Add · 写入</strong><br>保留并列陈述</div><div style="flex:1 1 145px;background:#def6ee;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>Search · 查找</strong><br>逐项比较可见值</div><div style="flex:1 1 145px;background:#fff0d6;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>交付</strong><br>只交付一致部分</div></div><figcaption>每一步都保留来源，便于回看。</figcaption></figure>

## 现状与研究边界

本地实验将两份通知调换顺序，系统两次都只交付“必须先通过回归测试”，并把日期列为待确认。再追加“星帆项目的发布日更正为周六”，查询日期才得到周六。

这是指定项目状态读取中的实验能力。缺少材料和相互冲突都能列出待查字段，尚不会向外索取新材料。它按明确字面值比较，近义改写也可能造成分歧。尚无独立新题成绩。

CertMem 研究在不同可接受的冲突修复方案下都成立的答案。这里仅比较同一项目、同一字段的显式值，不枚举任意依赖图上的全部解释。

哪些分歧会改变行动？如果只允许再查一份原件，先查日期还是测试条款更有用？

看最后一条很快。

保留分歧能避免猜日期。

把分歧限制在一个字段，其他工作就能继续。
