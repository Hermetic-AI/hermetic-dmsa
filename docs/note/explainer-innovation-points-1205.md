# 讲解二：已实现的 6 个创新点 + 未来可做的 5 个方向

> 保存日期：2026-12-05
> 说明：本文为对话讲解的**原样存档**，未做改写。配图以 SVG 代码块形式保留。

---

这次讲得清楚是因为我先去代码里核了一遍。我用同样的方式讲创新点——先核实，再打比方。

**核实过程中发现**：你这套东西的创新点其实比文档里写的多——我数了 6 个已实现的、5 个未来可做的。挨个用比喻讲。

---

# 一、已经做到的 6 个创新点

## 创新点 1：字段级记账 ——「哪个测试验证了哪次修改」

**这是你最硬的一个。**

**以前的做法**（`episodes.py` 老逻辑）：找"最后一个带 `path=` 的补丁"，当成这次成功的修改。

**问题在哪**。想象一个学生做作业：

| 步骤 | 做了什么 |
|---|---|
| 1 | 报告 bug：`cache.py` 读到陈旧数据 |
| 2 | 助手猜：加个 TTL 就行 ← **猜错了** |
| 3 | 助手改：cache key 漏了 tenant ← **这才是真修复** |
| 4 | 又顺手改了个 `ui.py`（跟这个 bug 无关） |
| 5 | pytest 通过 ← **但没说哪个测试** |

按"最后一个补丁"的规则，系统会把**第 4 步的 `ui.py`** 认成"这次成功的修改"，然后写下一条卡：

> 修复文件 = **ui.py** / 验证 = **test_cache 通过**

这条卡有三处错：修复文件认错人、前面两次尝试的功劳被吞掉、测试被硬安到一个根本没修好它的补丁上。

**你现在的做法**：不说"哪一整段成功"，而是说"**原文第几个字到第几个字，是这次成功的证据**"。

```
补丁 A（cache.py）:   原文 [35, 60)
验证 T1（test_cache）: 原文 [88, 95)
```

写进 `evidence_fields` 表，每条都标明是 `patch` 还是 `validation`。而且能处理**取代**——同一个补丁上后来的测试失败，会把之前的成功卡标成 `superseded`，并写一条 `invalidation` 记录指回那个失败的测试。

**为什么这是新的**：Mem0 / Zep / Letta 停在"一条记忆 ↔ 一段文本"，WikiTrace 停在"一条经验 ↔ 一次成败"。**没有一篇在字段级别回答过「这次会话改了三个文件、跑了两个测试，哪个测试验证的是哪个补丁」。**

配套的 `verification.py` 还解决了一个更细的问题：怎么知道哪个测试配哪个补丁。它的规则是——按路径记住本轮最近一次修改；具名测试必须能**唯一**定位到某个路径；同一条消息里的匿名"通过"只能关联**唯一**的待测修改；用户消息一来就清空重新算；含 `should / might / 预计` 的句子直接不算证据。

---

## 创新点 2：找"能分辨的证据" —— 从找相似到找能区分

**这个最漂亮，但也是最可惜的（收益为零）。**

**场景**：用户报"跨租户读到的价格不对"。两种可能根因：
- A：缓存键没带租户
- B：数据库查询过滤写错了

普通向量检索会找出一堆"以前也遇到过价格读错"的记录——**但这些记录当初的诊断可能就是错的**。跟着走就跟着错。

`selector.py` 干的是另一件事：找"**同一个检查，在两种不同修法下结果相反**"的历史记录。

| 历史记录 | 改法 | `test_price` 结果 |
|---|---|---|
| 记录 1 | 加了 tenant 前缀 | **通过** |
| 记录 2 | 改了查询条件 | **失败** |

同一个测试，两种改法，一过一败 → **这条证据能区分 A 和 B。**

**跟别人的区别**：CAVE-Mem 遇到不匹配的经验是**拒绝用**，你是**挑出对的那条用**。拒绝是防守，挑出是进攻。

**可惜的地方**：128 次执行里它触发了 24 次，**产出可用证据 0 次**。

---

## 创新点 3：控制变量法 —— 只差一个条件才算数

`observations.py` 的 `condition_notes` 找的是"**只差一个条件，结果就反了**"的对照。（检索侧由 `SearchPolicy.observation_weight` 启用，默认 `0`，需手动开启。）

比如历史里写着：
```
单租户 → 价格正常
跨租户 → 价格错误
```

唯一的变量是 `tenant`。系统会检查其他条件全都不变、只有这一个变了：

```python
sum(left[k] != right[k] for k in left) != 1   # 必须恰好差一个
```

- 差 0 个 → 条件一样，没信息，**丢掉**
- 差 2 个以上 → 多因素，说不清谁的锅，**丢掉**
- 恰好差 1 个 → **干净的对照证据**

这在科学方法里叫控制变量法。**你的系统在检索阶段自动做了这件事。**

它还排除三类话：假设句（`如果 / 猜测 / 应该 / maybe`）、否认句（`未 / 没有 / not / never`）、撤回句（`撤回 / 误报 / retract`）。而且撤回处理得很细——支持按 ID 撤回、按结构化字段撤回、按口语句撤回、按"撤回上一条"撤回，还专门防了"连续两次说撤回上一条会接着删更早的"这个坑。

---

## 创新点 4：行为重放回执 ——「同一个输入，以前会怎样」

这个是我读代码时觉得最精妙的一个，但文档里讲得不多。

`behavior_replay.py` 记录的是：**同一个输入，在旧版本和新版本里，外部能观察到的行为有什么不同**。（检索交付需 `history_chain=2`，默认 `0`，需手动开启。）

回执长这样：
```
[behavior-replay v1]
subject=sender identity
action=restore_sender
test=tests/test_signal.py::test_notify
reference=<旧版本哈希>
current=<新版本哈希>
sender.equal_distinct callbacks: reference=3, current=1
sender.equal callbacks: reference=3, current=3
```

翻译成人话：**"值相等但不是同一个对象"这种情况下，旧版本回调 3 次，新版本只回调 1 次；而"同一个对象"的情况下两版都是 3 次。**

**关键约束**（`if not changed or not changed <= controls: return None`）：
- 必须**有变化**
- 而且变化的指标必须是**对照组也测了**的指标

没有对照的变化不算证据。这就像做实验——你不能说"这个药有效"，你得说"同一只老鼠，吃药前血糖 10，吃药后 6，**而且对照组一直是 10**"。

**更绝的一处**：如果两条回执对同一个指标给出**不同数字**，它不挑一个，而是直接返回：

```
behavior_conflict=sender.equal_distinct callbacks reference/current=3/1 @A vs 3/2 @B
```

**主动报告矛盾，而不是掩盖矛盾。**

还有 `helpers` 字段：`value=input value, address=id(input)` —— 明确区分"值相等"和"是同一个对象"。这是 Python 里最容易搞混的两件事。

---

## 创新点 5：三段式历史链 —— 填不出来就写 missing

（检索侧开关 `SearchPolicy.history_chain` 默认 `0`，需手动开启。）

`history_chain.py` 输出固定三段：

```
entry=src/signal.py::register     ← 从哪进来
implementation=src/sender.py::send ← 真正要改的实现
patch_check=tests/test_x.py::test_y PASSED @切片ID ← 哪个测试验证过
```

**任何一段找不到，就写 `missing`，绝不猜。**

`patch_check` 的判定严格到有点苛刻：
1. 补丁里**真的定义了这个符号**（`location not in _locations(patch_text)` 就跳过）
2. 那张卡必须可见且是 `reported_success`
3. 恰好**一个**测试 ID，状态恰好是 `PASSED`

三条全过才算。少一条就是 `missing`。

还有一处我觉得很聪明：`if not choices or not any(choice[0] for choice in choices)` —— 如果所有候选跟题面**一个词都不重合**，它不硬挑一个，而是输出 `entry=missing`。

**比喻**：像填一张三格表，填不出来就写"查不到"，不许编。

---

## 创新点 6：敢弃答 ——「我治过的是另一个病」

`applicability.py` 的核心是**敢说不**。（检索侧开关 `SearchPolicy.applicability` 默认 `0`，需手动开启。）

看这段返回值：

```python
return (
    False, None,
    "Insufficient evidence: tenant isolation does not establish expiry or "
    "same-tenant behavior.",
)
```

翻译：**"历史证明的是『跨租户隔离』，你问的是『过期』——我不能用那个方子给你。"**

而且弃答的时候不是把这条丢掉，而是把它降级成 `diagnostic_only=True` 的**诊断说明**交付，还会告诉你该怎么补测：

```
"write the same SKU under two tenants and read both back. Then repeat within 
one tenant with an expired entry to isolate an expiry issue."
```

**比喻**：像老中医说"你这个症状我见过，但我那次治好的是另一个病，我不能拿那个方子给你，你要先去查这两项"。

大部分记忆系统要么给要么不给。**"不给，但说清楚为什么不给、下一步该查什么"——这个档位很少见。**

---

## 附带的第 7 个：可证伪的门禁（不是技术点，但审稿人最看重）

`release.py` 的规矩：
- 门禁只看**整题翻转**（`candidate_exit==0` 减 `baseline_exit==0`），不看 recall/NDCG 这类代理指标
- 跨仓 bootstrap 取 2.5% 分位作下界
- Feature 两条件各允许 2pp 退步
- 样本不足直接返回 `insufficient_support`，**不返回"通过"**

所以你现在的状态是"这个机制我写好了但没通过门禁，所以默认关掉"。

对比一下：MemScope 报"ALFWorld 50.75% → 71.64%"，MSCE 报"显著超越"。**你敢报"没通过门禁所以关掉"——这种诚实本身就是稀缺的。**

### 配图：已实现创新点与未来可做创新点地图

```svg
<svg viewBox="0 0 680 620" width="100%" role="img" xmlns="http://www.w3.org/2000/svg">
<title>已实现的六个创新点与五个未来可做方向的地图</title>
<desc>左栏是已实现的六个创新点及其当前实测收益；右栏是五个未来可做方向。已实现部分多数标注收益为零或默认关闭。</desc>
<defs>
<marker id="arrowhead" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
<path d="M2 1L8 5L2 9" fill="none" stroke="context-stroke" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
</marker>
</defs>

<text class="ts" x="40" y="26" fill="var(--muted-foreground)">已经做到的（代码里跑得通）</text>

<g class="c-teal">
<rect x="40" y="38" width="600" height="56" rx="8" stroke-width="0.5"/>
<text class="th" x="56" y="58" dominant-baseline="central" fill="var(--node-text)">1 字段级记账：哪个测试验证了哪个补丁</text>
<text class="ts" x="56" y="78" dominant-baseline="central" fill="var(--node-text-sub)">双字符区间锚点，可取代可失效；反例已被门禁拦住</text>
<text class="ts" x="624" y="58" text-anchor="end" dominant-baseline="central" fill="var(--node-text-sub)">已实现</text>
</g>

<g class="c-red">
<rect x="40" y="102" width="600" height="56" rx="8" stroke-width="0.5"/>
<text class="th" x="56" y="122" dominant-baseline="central" fill="var(--node-text)">2 找能分辨的证据：同一检查两种修法结果相反</text>
<text class="ts" x="56" y="142" dominant-baseline="central" fill="var(--node-text-sub)">触发 24 次，产出可用证据 0 次</text>
<text class="ts" x="624" y="122" text-anchor="end" dominant-baseline="central" fill="var(--node-text-sub)">收益为零</text>
</g>

<g class="c-red">
<rect x="40" y="166" width="600" height="56" rx="8" stroke-width="0.5"/>
<text class="th" x="56" y="186" dominant-baseline="central" fill="var(--node-text)">3 控制变量法：恰好差一个条件才配对</text>
<text class="ts" x="56" y="206" dominant-baseline="central" fill="var(--node-text-sub)">排除假设句、否认句、撤回句；开关默认关</text>
<text class="ts" x="624" y="186" text-anchor="end" dominant-baseline="central" fill="var(--node-text-sub)">默认关</text>
</g>

<g class="c-amber">
<rect x="40" y="230" width="600" height="56" rx="8" stroke-width="0.5"/>
<text class="th" x="56" y="250" dominant-baseline="central" fill="var(--node-text)">4 行为重放回执：同一输入以前会怎样</text>
<text class="ts" x="56" y="270" dominant-baseline="central" fill="var(--node-text-sub)">必须有对照组；两条回执矛盾时主动报告</text>
<text class="ts" x="624" y="250" text-anchor="end" dominant-baseline="central" fill="var(--node-text-sub)">已实现</text>
</g>

<g class="c-red">
<rect x="40" y="294" width="600" height="56" rx="8" stroke-width="0.5"/>
<text class="th" x="56" y="314" dominant-baseline="central" fill="var(--node-text)">5 三段式历史链：入口、实现、验证</text>
<text class="ts" x="56" y="334" dominant-baseline="central" fill="var(--node-text-sub)">填不出来就写 missing，绝不猜；开关默认关</text>
<text class="ts" x="624" y="314" text-anchor="end" dominant-baseline="central" fill="var(--node-text-sub)">默认关</text>
</g>

<g class="c-red">
<rect x="40" y="358" width="600" height="56" rx="8" stroke-width="0.5"/>
<text class="th" x="56" y="378" dominant-baseline="central" fill="var(--node-text)">6 敢弃答：证据不足时说明为什么不给</text>
<text class="ts" x="56" y="398" dominant-baseline="central" fill="var(--node-text-sub)">降级成诊断说明并给出补测方案；开关默认关</text>
<text class="ts" x="624" y="378" text-anchor="end" dominant-baseline="central" fill="var(--node-text-sub)">默认关</text>
</g>

<line x1="40" y1="436" x2="640" y2="436" stroke="var(--border)" stroke-width="0.5"/>

<text class="ts" x="40" y="460" fill="var(--muted-foreground)">未来可做的（按能不能立刻动手排）</text>

<g class="c-purple">
<rect x="40" y="472" width="294" height="58" rx="8" stroke-width="0.5"/>
<text class="th" x="56" y="492" dominant-baseline="central" fill="var(--node-text)">甲 归因审计基准</text>
<text class="ts" x="56" y="512" dominant-baseline="central" fill="var(--node-text-sub)">跨系统测绑定正确率，现在就能做</text>
</g>

<g class="c-purple">
<rect x="346" y="472" width="294" height="58" rx="8" stroke-width="0.5"/>
<text class="th" x="362" y="492" dominant-baseline="central" fill="var(--node-text)">乙 修地板</text>
<text class="ts" x="362" y="512" dominant-baseline="central" fill="var(--node-text-sub)">解题器基线 0/64，收益不可测</text>
</g>

<g class="c-purple">
<rect x="40" y="538" width="194" height="58" rx="8" stroke-width="0.5"/>
<text class="th" x="56" y="558" dominant-baseline="central" fill="var(--node-text)">丙 信任入环</text>
<text class="ts" x="56" y="578" dominant-baseline="central" fill="var(--node-text-sub)">权重现在只有 0.02</text>
</g>

<g class="c-purple">
<rect x="246" y="538" width="194" height="58" rx="8" stroke-width="0.5"/>
<text class="th" x="262" y="558" dominant-baseline="central" fill="var(--node-text)">丁 充分性路由</text>
<text class="ts" x="262" y="578" dominant-baseline="central" fill="var(--node-text-sub)">何时该回原文</text>
</g>

<g class="c-purple">
<rect x="452" y="538" width="188" height="58" rx="8" stroke-width="0.5"/>
<text class="th" x="468" y="558" dominant-baseline="central" fill="var(--node-text)">戊 区分力消融</text>
<text class="ts" x="468" y="578" dominant-baseline="central" fill="var(--node-text-sub)">证明是区分力而非量多</text>
</g>
</svg>
```

---

# 二、未来可能做的 5 个创新点

## 甲、归因审计基准 ——「这类错绑在业界有多普遍？」

**这是唯一一个现在就能做、且不需要 DMSA 变强的。**

你现在的处境有点像：我知道自己系统有 3 个归因错配的反例，但我不知道**别人是不是也这样**。

做法：写一个脚本，对同一批"多补丁 + 多测试"的会话，让 5 个系统（你的 + Mem0 + Zep + Letta + A-MEM）都跑一遍，算同一个指标：

> **验证测试 ↔ 补丁 的正确绑定率是多少？**

`projects/` 里 mem0 / zep / letta 都克隆好了，`AML/` 有 27 个竞品目录。素材是齐的。

**能产出三样东西**：
1. 一张五个系统的对比表 → 诊断论文的核心数据
2. 你自己系统的真实发生率 → 论文里"问题有多大"那一节
3. 一个公开可复现的评测集 → benchmark 论文

**但要小心一件事**：AuditEval/BPMA（Vidrih 2026）已经分析了 12 个记忆系统、提出五类 provenance 查询（origin / supersession / attribution / belief-at-time / contamination），并开源了 Memora。**"跨系统 provenance 审计"这个大题目被抢了。**

你只能主张更窄的那一层：**记录级的五类查询 ≠ 字段级的补丁↔测试绑定**。这个区分必须写清楚，否则审稿人第一轮就会问"这跟 BPMA 有什么区别"。

---

## 乙、修地板 ——「先证明你的尺子有刻度」

**这不是创新点，是前置条件。但它是所有事情里最急的。**

你现在的数字：64 组配对里，**基线通过数是 0**。

这意味着什么？相当于你拿一把没有刻度的尺子去量东西，然后说"我改进后量出来一样长"——废话，因为尺子本来就量不出差别。

**外部有个几乎一样的案例**：一个记忆基准在三个 reader 上都得 36% / 40% / 40%，看起来"reader 模型不重要"。外部审计发现两条检索路径在被测条件下是**惰性的**——基准实际测的是"这段内容有没有进上下文窗口"，而不是"检索有没有找到它"。修好 harness 后，同样的问题变成 36% / 48% / 76%，单变量对照把一个 reader 从 40% 拉到 76%。

**你可能就是这种情况。** 三条修法：
1. 换更强的解题器，或提高输出预算（现在 512 token，`first_json` 只有 14/28 就截断了）
2. 减少补丁格式失败（`applicable` 只有 6/28）
3. 加一个"证据已经到了但模型没用上"的诊断——Reglos 那篇发现它追查的失败里 **31% 的证据本来就在上下文里**，是 harness 失败不是记忆失败

**在地板修好之前，继续加检索机制只会增加不可测的复杂度。**

---

## 丙、信任入环 ——「别只在门口查，进门后也要管」

**现状**：`trust.py` 有完整的信任模型（确认 +0.15 / 反驳 −0.10 / 验证 +0.05 / 30 天半衰期），但 `trust_weight=0.02`——**几乎不参与排序**。而且它只影响排序，不影响冲突处理、合并、淘汰。

**外部教训**：MemGuard（2608.21867）的核心发现是——只在 admission 做一次性过滤，**无法治理"已经误接收、而且还在活跃"的记录**。它的做法是给每条候选附 `reward / confidence / label / uncertainty`，在 activation、retrieval、conflict resolution、merge、summary、archive 全程复用。full vs verifier-only 对照：67.4/63.7、83.6/79.8、58.4/52.0、51.8/46.8。

**更狠的一个教训**：TEPA（2608.07429）把 validity 建模成一等状态——同键新证据跟活跃先例冲突时**撤销**旧先例，保留已撤销历史供审计和重激活。在完全反转的场景下：

| 策略 | 准确率 |
|---|---|
| append-only | 0.210 |
| last-write-wins | 0.210 |
| **无记忆基线** | **0.309** |
| TEPA（撤销） | 0.950 |

**注意中间两行：append-only 和 last-write-wins 都低于"根本不用记忆"。** 也就是说，记忆系统在知识反转时可能**比不用记忆更糟**。

你的原文是 append-only，supersede 只作用在 `[episode]` 卡层。**这是未来最值得补的一块。**

---

## 丁、充分性路由 ——「什么时候该回原文」

**现状**：你有两层——`chunks`（原文）和 `[episode]` 卡（派生）。但检索时是固定策略，没有"什么时候该升级到原文"的判断。

**外部参照**：TierMem（2602.17913）用"摘要索引 + 不可变原始日志 + 充分性路由器"：默认查便宜的摘要，只有摘要不够时才升级到原始日志。在 LoCoMo 上 0.851 准确率（raw-only 是 0.873），同时**减少 54.1% 输入 token、60.7% 延迟**。

**为什么这个对你有用**：你现在 `max_chars=120000` / `max_tokens=32000` 是硬预算，装包时靠 `score_floor_ratio` / `per_session_limit` / `per_path_limit` 分配名额。但**没有"这条证据够不够回答这个问题"的判断**——不管问题简单还是复杂，都给差不多多的料。

而且你有个历史教训：曾经把交付压到 12 条做"紧凑包"，真实快照上交付量掉到请求量的 12%，风格类证据全丢。**加路由器必须在"省 token"和"不丢关键证据"之间有明确判据，不能靠砍总数。**

---

## 戊、区分力消融 ——「证明是'区分力'起作用，不是'证据变多'」

**这是保住创新点 2 的唯一办法。**

你现在的判别性检索有个致命的模糊地带：假如它真的让解题变好了，**你怎么知道是因为"这条证据能区分两种根因"，而不是因为"多给了一条证据"？**

设计四臂对照：

| 臂 | 给模型的证据 |
|---|---|
| 1 | 相似修复摘要 |
| 2 | 同一修复 + 适用条件 |
| 3 | 同一修复 + **能区分两个解释的历史测试** |
| 4 | 同一修复 + 同源、等长、相关但**不能区分**的测试 |

**第 4 臂是关键**。臂 3 和臂 4 的唯一差别是"能不能区分"，其他全一样（同样来源、同样长度、同样相关）。

- 如果 3 和 4 打平 → 收益来自"多了一条证据"，**区分力这个主张不成立**
- 如果 3 显著好于 4 → 才能说"是区分力在起作用"

这个设计能把"相关性混淆"彻底排除。**这是很强的实验设计**——但前提是地板先修好（乙），否则四臂全是 0。

---

# 三、最后说句实话

**你这套东西的真实状态**：

| | 状态 |
|---|---|
| 创新点数量 | 6 个已实现 + 5 个可做 |
| 代码质量 | `mypy` 零问题、`ruff src` 全过、905 测试通过 |
| 机制诚实度 | 极高——敢写 missing、敢报矛盾、敢弃答、敢关掉没过门禁的机制 |
| **实测收益** | **零** |
| 开关状态 | 6 个机制里 **4 个默认关闭** |

**所以问题不是"想法不够"，而是"这些机制从来没真正跑起来过"。**

创新点 2（判别性检索）触发 24 次产出 0 次、创新点 3/5/6 全部默认关闭——这说明要么是触发条件太严、要么是历史语料里根本没有满足条件的数据、要么是默认值定错了。**这个诊断（找出零产出的原因）是当前最值得做的第一件事**，因为它可能一次性解释清楚三个机制的沉默。

而甲（归因审计基准）是唯一"不依赖这个诊断、现在就能做、且不会白做"的——它同时喂诊断论文、自家发生率、公开评测集三条路。
