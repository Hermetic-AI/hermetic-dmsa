# 08 来源独立性与转发追踪

**Source Independence and Forwarding Lineage**

**一份通知转发一百次，也只能证明有人发过这一份通知。**

## 一、四封邮件里的预订决定

假设你负责青岚项目的年会。办公室约定，拿到两份分别签发的场地确认，才能预订。你打开邮箱，看见四封邮件都写着“选北厅”。

先自己选一次。你会直接订北厅，还是打开附件再看一眼？

现在把发件人的名字盖住，只看每封信引用的材料。

<figure style="margin:1.5em 0">
<svg viewBox="0 0 540 214" role="img" aria-label="原件 A 传给 B 和 E，B 又转给 C。四封邮件共有一份原件。另有独立声明 D。" style="width:100%;background:#f4f7fc;border-radius:16px">
<g fill="none" stroke="#557596" stroke-width="2.5"><path d="M140 71 H178 V40 H213 M178 71 V110 H213 M333 40 H385"/></g>
<g fill="#d9f4e6" stroke="#47845f"><rect x="20" y="46" width="120" height="50" rx="9"/><rect x="20" y="146" width="120" height="50" rx="9"/></g>
<g fill="#e1ebfc" stroke="#6588b6"><rect x="213" y="17" width="120" height="46" rx="9"/><rect x="213" y="87" width="120" height="46" rx="9"/><rect x="385" y="17" width="128" height="46" rx="9"/></g>
<g font-size="17" text-anchor="middle" fill="#192f48"><text x="80" y="77">原件 A</text><text x="273" y="46">转发 B</text><text x="449" y="46">再转发 C</text><text x="273" y="116">转发 E</text><text x="80" y="177">原件 D</text><text x="326" y="177">另有一份单独登记的确认</text></g>
</svg>
<figcaption>先遮住下方的 D。上面的四封邮件最终都指向 A。</figcaption>
</figure>

## 二、计数的陷阱

把内容相同的信合并，不就够了吗？

```python
approvals = len(set(mail.body for mail in inbox))
```

B 把“选北厅”改写成“地点为北厅”，这段程序会多算一份。现在加入另外签发的 D，它也只写了“选北厅”，程序又会少算一份。两次错误恰好可能互相抵消。只看总数，发现不了问题。

## 三、撤回一封信

给每份原件一个编号。转发也有自己的编号，另外记下它直接引用了谁。每次只改变一件事。

| 接到的消息 | 仍有效的原件 | 仍有效的转发 | 可以得出的判断 |
| --- | --- | --- | --- |
| A 被转发三次 | A | B、C、E | 北厅只有一份原件 |
| 另收到原件 D | A、D | B、C、E | 北厅有两份登记 |
| B 撤回自己的转发 | A、D | E | C 经由 B，也失去依据 |
| A 撤回原件 | D | 无 | 北厅仍有一份原件 |
| D 也撤回 | 无 | 无 | 地点待查 |

再试一个变化。假如 D 写的是南厅，哪怕有一百封信转发 A，也不能按票数决定场地。两个有效原件的地点有分歧，地点要单独核实。两份原件都认可的其他要求可以照常交付。

## 四、逐项保留依据

下面是用于说明原理的教学原型。每个字段值分别维护支持它的原件。转发可以帮助找回出处，不能凭空增加原件。

```python
for notice in visible_notices:
    if notice.is_original:
        attach_fields(notice)
    elif notice.is_forward:
        connect_to_parent(notice)
    elif notice.is_withdrawal:
        retire_branch(notice.target)
return fields_with_one_surviving_value()
```

<figure style="margin:1.5em 0"><div style="display:flex;flex-wrap:wrap;gap:12px"><div style="flex:1 1 145px;background:#e6effc;color:#16283b;border-radius:12px;padding:18px;text-align:left"><strong>Add · 写入</strong><br>保留原件编号和引用关系</div><div style="flex:1 1 145px;background:#def6ee;color:#16283b;border-radius:12px;padding:18px;text-align:left"><strong>Search · 追溯</strong><br>核对可见记录，沿引用找到原件</div><div style="flex:1 1 145px;background:#fff0d6;color:#16283b;border-radius:12px;padding:18px;text-align:left"><strong>交付 · 判断</strong><br>返回代表原句、原件数和转发数</div></div><figcaption>先确认还剩几份依据，再判断这些依据是否一致。</figcaption></figure>

## 五、目前能验证的范围

在 2026 年 12 月 17 日的本地演练中，第一份原件带着 150 条转发，模拟预订员选择等待。追加第二份同意北厅的原件后，它才选择北厅。撤回第一份后，它又选择等待。这里的“两份”是演练人为设定的条件，记忆系统不会自行下单。

这项实验只在主动读取项目状态时使用。它依靠消息里写清的编号和引用，支持多级转发。转发带正文时，系统核对能识别出的字段和值。引用断裂、改写后值不同或编号冲突，都会暂停交付。未注明来源的旧记录不能充当已经核实的另一份原件。

编号由发消息的人提供。两个编号可能来自同一个人，两名签发人还可能依赖同一份调查。现在只能核对声明的关系，无法验证身份、签名或判断隐蔽的共同来源。实验还没有经过独立新题验收。

| 已有研究 | 留给这项实验的问题 |
| --- | --- |
| LLM Memory After Source Revocation 研究撤销来源后残留的错误信息和误删的有效信息 | 一份原件撤回时，能否只撤掉依赖它的字段依据？ |
| CertMem 研究证据冲突时仍然能够确定的答案 | 只知道部分转发关系时，多少支持可以确认，还有多少只能标为未知？ |

收到四封邮件，先数得出四次传递。

追到原件，才知道有几份登记。

撤回其中一份以后，才看得出决定还靠什么成立。
