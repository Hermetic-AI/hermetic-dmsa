# 09 增量重算与按需重读

**Incremental State Maintenance and On-Demand Rereading**

**昨天已经核对过的记录，今天可以少算一遍。今天还有没有权看，仍要重新检查。**

## 一、预订员的第二天

你接手青岚项目的会场预订。昨天有一份北厅确认，后来又收到它的 150 份转发。办公室约定有两份单独签发的确认才预订。昨天查完，结论是等待。

今天收到另一份原件 B，也确认北厅。先自己试一次。为了决定能否预订，你会把昨天的 151 条记录再算一遍吗？

先假设原来的记录都没动。你只需要记得昨天有一份有效原件 A，再把 B 加进去。预订员现在有两份确认。

<figure style="margin:1.5em 0">
<svg viewBox="0 0 560 202" role="img" aria-label="两种方法均复核前151条记录和新增的B，全量方案重新处理152条，增量方案只追加B。" style="width:100%;background:#f4f7fc;border-radius:16px">
<g font-size="16" fill="#203752"><text x="22" y="31">第二天 · 同一批记录</text><text x="22" y="80">从头算</text><text x="22" y="146">接着算</text></g>
<g fill="#ffe6b9"><rect x="108" y="51" width="336" height="46" rx="9"/><rect x="454" y="51" width="84" height="46" rx="9"/><rect x="454" y="117" width="84" height="46" rx="9"/></g>
<rect x="108" y="117" width="336" height="46" rx="9" fill="#cdeee2"/>
<g fill="#203752" font-size="16" text-anchor="middle"><text x="276" y="80">复核原文，重算 151 条</text><text x="276" y="146">复核原文，复用昨天的结果</text><text x="496" y="80">算 B</text><text x="496" y="146">算 B</text><text x="280" y="188">两种方法都要重新确认今天的可见范围</text></g>
</svg>
<figcaption>黄色是需要处理的事件，绿色是核对后能沿用的部分。图块宽度不代表耗时。</figcaption>
</figure>

## 二、只记住上一次答案

既然昨天查过，记住最后那句话不就够了吗？

```python
if question in yesterday:
    return yesterday[question]
```

昨天的答案是“等待”。今天问的还是“现在可以订北厅吗”，答案已经变了。只保存最后一句话，还会丢掉支持它的原件。明天 A 被撤回时，预订员甚至不知道该从哪里扣掉一份。

## 三、把变化分开处理

| 只改变一件事 | 照抄旧结果的后果 | 这次怎么处理 |
| --- | --- | --- |
| B 追加到末尾 | 漏掉第二份确认 | 核对旧记录的顺序、编号和正文摘要，只处理新来的 B |
| A 被明确撤回 | 还以为有两份批准 | 撤下 A 和它的转发，保留 B 的支持 |
| 想查昨天 | 把今天的 B 算进昨天 | 按所问版本单独重建，不覆盖今天的进度 |
| 原件突然不可读 | 泄露昨天还能看到的内容 | 重新核对可见性，无法完整核对就暂停交付 |

改变旧记录的顺序或正文，也可能改变哪次更正最后生效。只有旧记录仍完整地排在最前面，才允许接着算。开头一旦对不上，就从可见记录重新建立状态。

下面是用于说明原理的教学原型。复用的是字段与来源的位置关系，交付的原句重新取自本次核准的记录。

```python
rows = read_visible_records()
if not verified(rows):
    return unavailable()
state = empty_state()
if current_query and same_prefix(rows, previous):
    state = previous.state
for event in rows[state.processed:]:
    state.apply(event)
return resolve_quotes(state, rows)
```

<figure style="margin:1.5em 0"><div style="display:flex;flex-wrap:wrap;gap:12px"><div style="flex:1 1 145px;background:#e6effc;color:#16283b;border-radius:12px;padding:18px;text-align:left"><strong>Add · 写入</strong><br>登记原句和写入顺序</div><div style="flex:1 1 145px;background:#def6ee;color:#16283b;border-radius:12px;padding:18px;text-align:left"><strong>Search · 核对</strong><br>检查可见性和旧记录，处理变化</div><div style="flex:1 1 145px;background:#fff0d6;color:#16283b;border-radius:12px;padding:18px;text-align:left"><strong>交付 · 重读</strong><br>取回当前代表原句，重新检查预算</div></div><figcaption>在查询时更新字段，不给每次写入都增加一轮项目重算。</figcaption></figure>

## 四、实际节省了什么

2026 年 12 月 17 日，在临时本地库里让模拟预订员经历六次变化。每一步都先问一次，再重复问十次。对照组每次从头算，实验组尝试利用上一次进度。两者共用相同的写入，轮换查询先后顺序。

| 每轮 66 次查询 | 从头算 | 接着算 |
| --- | --- | --- |
| 应用通知的次数 | 10,131 | 156 |
| 三轮读取总耗时，逐轮列出 | 183.4、183.9、184.9 毫秒 | 159.6、160.7、161.2 毫秒 |
| 第一次面对空白进度 | 处理 151 条 | 同样处理 151 条 |

三轮的 198 次成对读取中，返回内容逐次相同。每轮共用的写入约 31 毫秒。实验组最后保留的项目进度占用约 73 KiB，这是 Python 对象大小的估算。两组都要读记录、核对权限和取回原句，所以少算次数与节省时间的比例相差很大。

这是一组反复读取同一项目的合成演练。换成只查一次的项目，可能没有收益。目前每个服务实例最多保留八个项目的进度，历史查询单算，重启后重新开始。项目读取仍有候选数量上限，尚未验证两千条同项目记录，也没有独立新题成绩。

| 已有研究 | 值得继续检验的问题 |
| --- | --- |
| Build on Recall 探索读取时按需建立并复用局部结构 | 项目频繁切换时，省下的重算成本能否抵消保留进度的开销？ |
| Revision-Ready Memory 关注前提变化后能否重新计算 | 原件变化时，能否只重建受影响的字段，同时与完整回放保持一致？ |

从头重读能找回过去。

保存处理进度能减少重复计算。

每次仍能核实今天的依据，才可以放心接着算。
