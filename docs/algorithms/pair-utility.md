# 03.1 多条记忆的协同贡献

**Paired Memory Interaction Effects**

**两条单独没用的线索，放在一起可能刚好够做对一件事。**

## 两张通知

| 顺序 | 你收到的话 |
| --- | --- |
| 第一张 | 通知甲只说星帆项目改在周三发布。 |
| 第二张 | 通知乙只说星帆项目必须先通过回归测试。 |

假定接班人要同时填对日期和发布条件才算成功。先猜一猜，单独给他甲或乙，会有几次成功？

一次成功给所有出现过的线索加分，容易奖励旁边无关的消息。逐条单测又可能把甲乙一起淘汰。

<figure style="margin:1.5em 0"><div style="display:flex;flex-wrap:wrap;gap:12px"><div style="flex:1 1 145px;background:#e6effc;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>单独看</strong><br>甲缺条件，乙缺日期</div><div style="flex:1 1 145px;background:#def6ee;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>一起看</strong><br>日期与条件都齐全</div></div><figcaption>同样两张通知，分开看每一项。</figcaption></figure>

## 每次只改一个条件

直接这样写，哪里会出错？

```python
for card in returned:
    reward(card, task_success)
```

| 变化 | 直觉的漏洞 | 更稳妥的做法 |
| --- | --- | --- |
| 空手也能答对 | 把原本能做的算成收益 | 增加无记忆对照 |
| 两条都能独立解题 | 负交互被误判为伤害 | 另算合用是否输给单条 |
| 混进另一项目 | 有了两条反而答错 | 单列合用导致的退步 |

## 教学原型

下面的教学原型省略了权限核对和输入检查，只展示关键判断。

```python
base, a, b, both = run_four_conditions()
interaction = both - a - b + base
net = both - base
harm = both < max(a, b, base)
```

四组用相同的题、读者和预算，每次做对记一分，做错记零分。下面是手算示例。

| 空手 | 甲 | 乙 | 合用 | 交互 | 判断 |
| --- | --- | --- | --- | --- | --- |
| 0 | 0 | 0 | 1 | 1 | 互补 |
| 0 | 1 | 1 | 1 | −1 | 信息重复，合用没有带坏 |
| 0 | 1 | 0 | 0 | −1 | 合用丢了原有成功 |

同一个负数可以来自重复，也可以来自破坏。要一起报告净收益和退步次数。
## 在记忆系统中的位置

<figure style="margin:1.5em 0"><div style="display:flex;flex-wrap:wrap;gap:12px"><div style="flex:1 1 145px;background:#e6effc;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>Add · 写入</strong><br>保存两条独立来源</div><div style="flex:1 1 145px;background:#def6ee;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>Search · 查找</strong><br>固定检索后的材料</div><div style="flex:1 1 145px;background:#fff0d6;color:#18283b;border-radius:12px;padding:18px;text-align:left"><strong>交付后</strong><br>离线比较四组结果</div></div><figcaption>每一步都保留来源，便于回看。</figcaption></figure>

## 现状与研究边界

本地清单实验实际写入两份材料，再分别遮住其中一份或两份。固定的清单核对器只在两项齐全时通过。它验证了四组比较能运行，无法证明换成真实助手后仍有效。

实验可以按相同读者、材料顺序和预算汇总多道题，再用没参与选择的题比较“总是给两条”“不给”和“只给候选组合”。建议保留在离线报告里。线上收到任务成功时，只有此前已确认相关且实际返回的来源才获得验证计数。

T²-Cache 分开估计一条经验的收益与风险。DC-Bench 固定当前观察，只改变会影响行动的历史事实。这里要研究两条证据合用时的额外贡献。

换一个项目还能复现互补吗？同样的两条记忆换个交付顺序后，合用的好处能否保留？

先数独自能做对多少。

再看两条合用改变了多少。

最后要在新任务上确认，这种组合还值得用。
