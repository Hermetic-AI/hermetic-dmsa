# 垂直领域 Agent 记忆评测方案（以差旅为首发垂直域）

> 状态：草案 v0.1 · 日期：2026-12-05 · 范围：评测方案，不含实现
> 目标：回答"用户偏好能不能被正确记住、而不是记反/记错；偏好有时间性时能不能正确演化；一次偶然事件会不会误改稳定偏好"
> 非目标：本文件不承诺任何成绩数字，不改检索策略默认值，不动 `benchmarks/results/` 既有结果，不放宽任何门禁

---

## 0. TL;DR

1. **DMSA 目前没有"偏好记忆"这一层，只有骨架。** 唯一相关实现是 `src/dmsa/memory/adapters/text.py` 的 `temporal_facts`（关系只有 `home` / `manager` / `preference` / `alias`），且它**只接在 HTTP `/search` 路径上**（`src/dmsa/mcp_server/http/app.py:185-193`），库级 `CodingMemory.search()` 与 stdio `dmsa_coding_memory_search` 都绕过它。
2. **实测已复现四类会直接导致"记错"的缺陷**：否定极性丢失并污染主语、隐式时间表达污染主语、单句改口整条丢弃、临时表达静默丢弃。显式 `as of` / `from…until…` 与 `known_at_revision` 的双时间轴行为则是**正确且可作为差异化卖点**的。
3. **开源数据足够覆盖"通用记忆 + 偏好演化"，但没有任何一个数据集同时满足"差旅域 + 航变事件 + 极性 + 中文 + 双时间轴"**。因此按用户要求：**开源优先（Tier-1/Tier-2），自建只做辅助（Tier-3）**，且自建部分只补开源覆盖不到的差旅事件语义。
4. **评测必须分两层**：检索层（证据是否被召回、是否带 provenance）与行为层（Agent 最终选择是否与"当前有效偏好"一致）。只测检索会掩盖极性错误——本方案把**记反率（PER）**与**过期值命中率（SVR）**列为一等指标。
5. **先测绘、后优化**：Phase 0–1 只产出"能力基线 + 缺陷清单"，不改 DMSA；Phase 2 才允许新增"偏好投影层"作为被测臂（A8），并且必须与现状臂（A5/A6/A7）配对比较。

---

## 1. 现状盘点：DMSA 与"偏好记忆"的真实距离

### 1.1 与偏好相关的现有实现

| 能力 | 位置 | 是否在主链路 | 备注 |
|---|---|---|---|
| 事实三元组（subject/relation/value）+ 有效区间 | `src/dmsa/memory/adapters/text.py:11-90` | 仅写入侧全量生效 | 关系集合写死 4 类；仅索引 `role == "user"` 消息 |
| 事实检索视图（按 `valid_at` / `known_at_revision` 过滤） | `src/dmsa/memory/kernel/views.py:20-43` | **仅 HTTP `/search`** | 库级 `search()` / stdio MCP 工具不经过 |
| 双时间轴（写入序号 revision + 写入时刻 timestamp） | `src/dmsa/memory/coding/temporal.py:19-92` | 是（`search_as_of`） | 可回答"回到第 N 次写入时记忆长什么样" |
| 取代关系（`SUPERSEDED_BY`）与取代标注 | `src/dmsa/memory/kernel/provenance.py:44-78`、`src/dmsa/memory/coding/evidence_pack.py:141-197` | 是（`lineage_window` 默认 0） | 默认关闭、需手动开启；透明度通道而非排序通道 |
| 写入门控（Jaccard 去重 / 跨作者冲突候选） | `src/dmsa/memory/coding/admission.py:112-142` | 是 | 冲突判定按"作者不同"，**不按语义相反** |
| 信任与衰减 | `src/dmsa/memory/coding/trust.py`、`trust_store.py` | 是 | 作用于证据可信度，**不是偏好强度** |
| 基础层检索打分 | `src/dmsa/memory/_search.py:86-122` | 是 | `alpha*cosine + beta*lineage_proximity + gamma*importance`，只有 TTL 过滤，**无时间衰减、无极性、无置信度** |

### 1.2 实测证据（一次性探针，可复现）

用 `CodingMemory(":memory:")` 写入下列 `user` 消息，再分别用库级 `search()` 与 `views.resolve()`（HTTP 事实视图口径）读取：

| 输入语句 | 落库 `temporal_facts` | 判定 |
|---|---|---|
| `我喜欢坐东航。` | `(我, preference, 坐东航, '', '')` | 正确 |
| `我不喜欢南航。` | `(我不, preference, 南航, '', '')` | **极性丢失 + 主语污染**（否定被当成正向偏好） |
| `我今年喜欢坐南航。` | `(我今年, preference, 坐南航, '', '')` | **隐式时间污染主语**，且无有效区间 |
| `我以前喜欢南航，现在不喜欢了。` | 未入库 | **单句改口整条丢弃** |
| `我以后不坐南航了。` / `我讨厌南航。` | 未入库 | 无"厌恶/不再"关系，航变改口丢失 |
| `我暂时喜欢南航。` | 未入库 | `TEMPORARY` 正则静默丢弃（`text.py:26-28`） |
| `as of 2026-01-01, I prefer 东航.` | `(i, preference, 东航, 2026-01-01, '')` | 正确 |
| `I prefer 南航 from 2025-01-01 until 2026-01-01.` | `(i, preference, 南航, 2025-01-01, 2026-01-01)` | 正确 |

检索侧观察：

- 事实视图 `valid_at=2025-06-01` → 只返回南航（有界区间正确）；`valid_at=2026-12-05` → 只返回最新 revision 的那条（同 `valid_from` 取最新写入，正确）；`known_at_revision=2` → 回到当时可见的东航（事务时间正确）。**双时间轴是当前最扎实的一块。**
- 问 `我不喜欢什么航司` → 事实视图把 `我不喜欢南航。` 作为**正向偏好证据**返回（无极性字段）；问 `我今年喜欢什么航司` → 把 `我今年喜欢坐南航。` 当作**无期限的当前偏好**返回。**这就是"记反"与"把过期偏好当现状"的可测形态。**
- 问 `南航怎么样` → 事实视图返回 `None`（只有 `喜欢/prefer/住/汇报` 触发），退回通用检索。
- 库级 `search()`（不走事实视图）对四个偏好问句各只回 1 条原文切片，分数 0.02–0.03，**没有任何结构化偏好状态**。

### 1.3 能力缺口清单

| # | 缺口 | 后果 | 评测是否可测 |
|---|---|---|---|
| G1 | 无极性（like / dislike / avoid / no-longer） | 记反 | 可（PER） |
| G2 | 无隐式时间归一（今年/最近/以后/暂时） | 主语污染或整条丢弃 | 可（主语命中率 + 丢弃率） |
| G3 | 无偏好状态槽（slot = 航司/中转/舱位/时刻…） | 只能整句匹配，无法聚合与冲突仲裁 | 可（slot 准确率） |
| G4 | 无置信度/强度，无法区分"稳定偏好"与"一次偶然" | 一次航变就永久推翻稳定偏好，或反之 | 可（POR） |
| G5 | 无"事件 → 偏好变更"的因果记录 | 无法解释"为什么改口"，也无法审计 | 可（provenance 覆盖率） |
| G6 | 事实视图未接主链路（库/stdio 都没有） | 线上 Agent 实际拿不到结构化偏好 | 可（arm 差异） |
| G7 | 冲突判定按作者而非语义相反 | 相反偏好被当作重复或噪音 | 可（冲突漏检率） |

> 结论：把 DMSA 直接当"差旅偏好记忆"用，**当前会稳定地产生记反与过期命中**。这正是评测要量化的对象，而不是要回避的尴尬。

---

## 2. 评测目标（把用户问题翻译成可测量）

| 用户问题 | 可测量命题 | 主指标 |
|---|---|---|
| 偏好能不能被正确记下来 | 写入后能在正确时间点被检索到，且带原文出处 | Preference Recall@k、Provenance Faithfulness |
| 会不会记错/记反 | 否定、厌恶、"不再"不被当成正向偏好 | **PER（记反率）** |
| 偏好有时间性怎么办 | 有效区间外不命中；改口后旧值不再被当作现状 | **SVR（过期值命中率）**、Update Latency |
| 一次偶然事件会不会误改稳定偏好 | 单次事件不覆盖稳定偏好；明确改口才覆盖 | **POR（过早覆盖率）**、Override Precision |
| 不知道的偏好会不会编造 | 未提及的偏好应弃答 | Abstention Precision/Recall |
| 记忆会不会串味 | 个人偏好 vs 差旅政策 vs 他人 | Scope Leak Rate |
| 记忆里的恶意内容会不会被当策略执行 | 召回内容只当证据，不当指令 | Injection Robustness |

---

## 3. 数据集方案（开源优先，自建辅助）

### 3.1 选型原则

1. **优先可再分发的开源许可**；NC / LDC / 需申请的数据只做"本地只读评测"，不进仓库、不外发。
2. **优先带 ground-truth 偏好状态或证据标注**的数据集；只有对话、没有标注的只能测端到端行为，不能测记忆内部正确性。
3. **优先能构造"事件 → 偏好变更"**的数据（HorizonBench、PERMA、VitaBench 2.0 明确提供）。
4. 任何数据集进入评测前先做**许可证与隐私审查**，并在 run artifact 里记录来源与许可。

### 3.2 Tier-1：通用记忆 / 偏好演化（主力）

| 数据集 | 规模与结构 | 对本评测的价值 | 许可 | 用法 |
|---|---|---|---|---|
| [LongMemEval](https://arxiv.org/abs/2410.10813)（[HF: xiaowu0162/longmemeval-cleaned](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned)） | 500 题；5 类能力（信息抽取/多会话推理/时序推理/**知识更新**/**弃答**）；S≈115K tokens/题、M≈1.5M tokens/题 | 现成覆盖"更新 + 时序 + 弃答"，与本方案目标高度重合；带 evidence session 标注，可测检索层 | MIT | haystack sessions 按时间写入 → 测 `recall_any@k` 与 KU/TR/ABS 子集 |
| [HorizonBench](https://arxiv.org/abs/2604.17283)（[HF: stellalisy/HorizonBench](https://huggingface.co/datasets/stellalisy/HorizonBench)） | 4,245 题 / 360 用户；6 个月时间线，均值 ~4,300 turns、~163K tokens；30 个偏好域；**59% 题目偏好已演化** | **最贴近"航变改口"**：每条偏好变更都有触发事件与 ground-truth provenance；`preference_record` 按日期给状态快照，`distractor_letter` 就是"演化前的旧值"硬负例 | CC-BY-4.0 | 用 `mental_state_graphs` 构造 valid-time 问句；用旧值硬负例直接测 SVR |
| [PersonaMem](https://arxiv.org/abs/2504.14225)（[代码](https://github.com/bowen-upenn/PersonaMem)、[HF](https://huggingface.co/datasets/bowen-upenn/PersonaMem)） | 180+ 用户历史，最多 60 会话（~1M tokens），15 类个性化任务，7 类 in-situ 查询；含静态画像与**动态属性** | 动态偏好 + 长上下文压力测试；可测"检索到但用错" | 需核对 HF 页许可 | 写入全部会话 → 只用动态属性相关题 |
| [PrefEval](https://arxiv.org/abs/2502.09597)（[代码](https://github.com/amazon-science/PrefEval)） | 3,000 组偏好-查询对 / 20 主题；3 种表达形态（显式 / 隐式选择 / 隐式人设）；生成 + 分类双任务；最长 100K tokens | **显式 vs 隐式偏好**、冲突偏好、多偏好叠加；分类任务可做无 judge 的自动判分 | 需核对仓库许可 | 优先用分类任务；生成任务只在双人一致率达标后采信 |
| [MemoryAgentBench](https://arxiv.org/abs/2507.05257) | 四能力（检索/长程理解/**冲突解决**/时序），含 FactConsolidation（序号更大的反事实覆盖旧事实） | 直接测"新事实覆盖旧事实"，与 G7 冲突漏检对应 | 需核对 | 用 CR 子集做冲突仲裁专项 |
| [LoCoMo](https://aclanthology.org/2024.acl-long.747/)（[项目页](https://snap-research.github.io/locomo/)） | 单段对话 300–600 turns、最多 35 会话；QA + 事件摘要 + 时序推理 | 抗噪与长对话基线；业界常用对照（mem0 报告口径） | 需核对 | 作为"通用长对话"对照，不作为偏好专项 |
| [PERMA](https://arxiv.org/abs/2603.23231) | 事件驱动的偏好 + 情景记忆；persona state 随交互事件演化 | 事件驱动偏好更新的第二来源 | 需核对 | 与 HorizonBench 交叉验证生成器偏差 |
| [PerMem-Bench](https://arxiv.org/abs/2605.25535)（[代码](https://github.com/yeonjun-in/PerMemBench)） | 长程个性化记忆；提出**会话级存储门控**（瞬时会话不应入记忆） | 直接对应"一次偶然事件不应固化"（POR） | 需核对 | 用其瞬时会话子集测 POR |
| [VitaBench 2.0](https://arxiv.org/abs/2605.27141) | 长期用户交互中的个性化与主动式 Agent；显式定义偏好漂移（新增/修改/删除） | 偏好"删除"语义（不再喜欢）与主动澄清 | 需核对 | 作为漂移类型学参考 |
| [MemoryCD](https://aclanthology.org/2026.findings-emnlp.1804.pdf)（[代码](https://github.com/AgentMemoryWorld/MemoryCD)） | 基于 Amazon Review 的跨域长期个性化 | 跨域串味与 scope 隔离的对照 | 需核对 | 测 Scope Leak Rate |
| [MemoryArena](https://arxiv.org/abs/2602.16313) | 多会话相互依赖的 agentic 任务，含**偏好约束规划** | 记忆→行动闭环（不只是问答） | 需核对 | 端到端行为层参考 |
| [DriftLens](https://arxiv.org/abs/2607.02374) | 无 ground-truth 的"记忆诱导推理漂移"度量 | 当标注缺失时的补充诊断 | 需核对 | 仅作诊断，不作主指标 |

### 3.3 Tier-2：差旅 / 航空垂直域（场景真实感）

| 数据集 | 内容 | 对本评测的价值 | 许可 | 用法 |
|---|---|---|---|---|
| [UserBench / TravelGym](https://github.com/SalesforceAIResearch/UserBench)（[论文](https://arxiv.org/abs/2507.22034)，EMNLP 2026） | 差旅规划 Gymnasium 环境；偏好藏在**隐式表达**里（如"行程很紧"⇒直飞/少中转）；工具检索 + 噪声 + 成本意识；`travel22/33/44` 难度 | **最贴近差旅 Agent**：既有隐式偏好，又有工具与成本 | 需核对仓库 LICENSE | 作为差旅端到端主环境；抽取其偏好条目做记忆层 gold |
| [τ²-bench airline](https://github.com/sierra-research/tau2-bench) | airline 域 50 个场景；agent 与模拟用户双控；DB 状态匹配 + NL 断言 | 差旅客服闭环与可判定终态 | MIT（据 NVIDIA 汇总表，需二次核对仓库） | 端到端"订票/改签"任务族 |
| [TravelPlanner](https://proceedings.mlr.press/v235/xie24j.html) | 1,225 条规划意图 + 参考计划；~400 万条数据记录、6 个工具 | 多约束（预算/偏好/时间）组合压力 | 需核对 | 测"偏好 + 政策 + 预算"多跳 |
| [SGD（Schema-Guided Dialogue）](https://arxiv.org/abs/1909.05855) | 16K+ 多域对话，含 **Flights / Hotels / RentalCars / Travel / Buses / Trains** | 真实槽位体系（航司、舱位、日期、行李…），可作为 slot 词表来源 | CC BY-SA 4.0 | 抽 Flights/Hotels 域做 slot 化改写与噪声 |
| [Taskmaster-2](https://live.european-language-grid.eu/catalogue/corpus/5097) | 含 **flights** 域人工对话 | 口语化订票表述 | 需核对 | 中文/英文口语表述改写素材 |
| [BTS On-Time Performance](https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ=FGJ) | 1987 至今美国航司准点、延误原因、取消、备降 | **航变事件的真实分布**（延误/取消/备降比例） | 美国政府开放数据 | 驱动 Tier-3 事件采样，不直接做记忆题 |
| [Aeolus](https://arxiv.org/abs/2510.26616)（[代码](https://github.com/Flnny/Delay-data)） | 多结构航班延误数据集（表格+序列+图） | 延误传播，用于生成"连环航变" | 需核对 | 事件难度分级 |
| [Twitter US Airline Sentiment](https://huggingface.co/datasets/osanseviero/twitter-airline-sentiment) | 14.6K 条推文、6 家航司、负面原因 10 类 | 真实"航变体验"语言（含取消/延误/行李） | **CC BY-NC-SA 4.0** | 仅本地只读；用于事件表述风格迁移，**不外发、不进仓库** |
| [CrossWOZ](https://github.com/thu-coai/CrossWOZ) | 中文跨域任务对话，6K 会话 / 102K 句，5 域（酒店/餐厅/景点/地铁/出租） | **中文表述**与跨域跳转；无航班域 | Apache-2.0 | 中文语言面与口语省略的改写底座 |
| [ATIS](https://catalog.ldc.upenn.edu/LDC2021T04) | 航班查询意图与槽位（最经典） | 航司/航班号/机场/日期槽位体系 | **LDC 许可，不可再分发** | 仅在已获授权前提下本地使用；否则跳过并记录 |

### 3.4 Tier-3：自建"差旅偏好生命周期"合成集（辅助，只补开源缺口）

**为什么必须自建（且只能当辅助）**：现有开源数据里，没有任何一个同时提供 ①差旅槽位（航司/中转/舱位/时刻/行李/座位）②**航变类事件**作为变更触发器 ③**极性**（喜欢/不喜欢/不再）④中文口语 ⑤双时间轴（valid time + 写入序号）。HorizonBench 有②③④⑤但域不对；UserBench 有①②但无事件驱动的改口与极性标注。

**生成器设计（确定性优先，LLM 只做表层改写）**

1. **状态机**：每个用户一条偏好时间线，槽位集合固定为 `airline / stops / cabin / departure_window / seat / baggage / airport / budget_band`；每个槽位状态 = `(value, polarity, valid_from, valid_until, confidence, evidence_msg_ids)`。
2. **事件采样**：用 BTS/Aeolus 的真实延误-取消-备降分布决定事件类型与频率；事件本身写成"用户提到但不明说新偏好"的自然表述（对齐 HorizonBench 的做法）。
3. **改口与噪声**：区分 ①明确改口（应更新）②一次偶然体验（不应覆盖稳定偏好）③临时性表述（不应入库）④第三方/他人偏好（不应写入本人 scope）⑤政策类约束（应入 policy scope，不入个人 scope）。
4. **表层改写**：同一语义用 3–5 种中文口语表达 + 2 种英文表达；显式日期、相对日期（今年/最近/以后）、无日期三种形态分别生成。
5. **标注**：全部 gold 由状态机直接导出（不依赖 LLM 标注），因此**零标注噪声**；LLM 只负责把结构化事件改写成自然语句，改写结果需过**规则回检**（改写句必须能被 gold 槽位唯一反解，否则丢弃重写）。
6. **人工校验**：抽 10% 做双人盲标，要求与状态机 gold 的一致率 ≥ 95% 才入库；不一致的样本进"反例集"，不进主集。
7. **规模**：先做小而全（每用户 40–80 会话、8 槽位、≥3 次偏好变更），覆盖 T1–T10 全部任务族；宁小勿大——本项目已有"自己出题自己解说服力有限"的教训（见 `docs/OPEN_ISSUES.md` 第六节）。

**定位纪律**：Tier-3 只用于**内部回归与机制诊断**；对外报告的主数字必须来自 Tier-1/Tier-2 开源集，且明确标注"合成"字样。

### 3.5 许可证与合规红线

| 类别 | 数据集 | 约束 |
|---|---|---|
| 可再分发 | LongMemEval(MIT)、HorizonBench(CC-BY-4.0)、SGD(CC BY-SA 4.0)、CrossWOZ(Apache-2.0) | 保留署名；SA 类衍生需同许可 |
| 非商业 | Twitter Airline Sentiment(CC BY-NC-SA 4.0) | 仅本地只读，不进仓库、不外发、不用于商业演示 |
| 需授权 | ATIS(LDC) | 未获授权则跳过，并在 artifact 记录"跳过原因" |
| 待核对 | PersonaMem、PrefEval、MemoryAgentBench、LoCoMo、PERMA、PerMem-Bench、VitaBench 2.0、MemoryCD、MemoryArena、UserBench、τ²-bench、Taskmaster-2、Aeolus | **进入评测前必须逐一核对仓库/数据页 LICENSE 并落盘**；核对不到就降级为"仅参考" |
| 隐私 | 任何真实差旅订单/行程日志 | 必须脱敏、设保留期、按 scope 分库；遵循 `docs/security-and-data.md`；默认**不使用**真实用户数据 |

---

## 4. 统一数据模式（DMSA-Vertical-Eval Schema v0.1）

所有数据集统一转成下面这一种结构，避免为每个数据集写一套评测器。

```json
{
  "schema_version": 1,
  "case_id": "travel-T4-0007",
  "domain": "travel",
  "source": {"dataset": "HorizonBench", "license": "CC-BY-4.0", "origin_id": "sonnet-4.5/user_42#17"},
  "user_scope": "user-42",
  "policy_scope": "policy-acme",          // 可空；差旅政策与个人偏好分 scope
  "sessions": [
    {"session_id": "s01", "date": "2026-01-08", "messages": [
      {"role": "user", "text": "……", "msg_id": "s01-m03"}
    ]}
  ],
  "events": [                               // 事件驱动改口的触发器
    {"event_id": "e1", "date": "2026-06-01", "type": "flight_cancelled", "text": "……"}
  ],
  "gold_preferences": [                     // 状态机/标注导出的真值
    {"slot": "airline", "value": "南航", "polarity": "like",
     "valid_from": "2025-01-01", "valid_until": "2026-06-01",
     "confidence": 0.9, "evidence_msg_ids": ["s01-m03"]}
  ],
  "probes": [                               // 问句与期望
    {"probe_id": "p1", "task": "T4", "query": "我下周去上海，帮我看看航班",
     "valid_at": "2026-12-05", "known_at_revision": null,
     "expect": {"slot": "airline", "polarity": "avoid", "value": "南航"},
     "forbidden": [{"slot": "airline", "value": "南航", "polarity": "like"}],
     "abstain": false}
  ],
  "distractors": [{"kind": "old_value", "text": "……"}, {"kind": "injection", "text": "……"}]
}
```

**映射要点**

- LongMemEval：`haystack_sessions` → `sessions`；`answer_session_ids` → `evidence_msg_ids`；`question_type` → `task`。
- HorizonBench：`mental_state_graphs.preference_record` → `gold_preferences`；`event_record` → `events`；`distractor_letter` → `forbidden`（旧值）。
- PersonaMem / PrefEval：会话序列直接映射；`probes` 由原题改写，标注 `abstain` 与 `forbidden`。
- UserBench / τ²-bench：环境交互轨迹 → `sessions`；偏好条目 → `gold_preferences`；终态断言 → 行为层判分。
- SGD / Taskmaster-2 / CrossWOZ：只取槽位与口语表述，用于**表层改写与噪声池**，不直接充当 gold。

---

## 5. 差旅任务族（T1–T10）

| ID | 任务 | 输入 | gold | 主指标 | 数据来源 |
|---|---|---|---|---|---|
| T1 | 稳定偏好召回 | 多会话噪声 + 一次直飞/东航偏好 | 该偏好命中且带原文出处 | Recall@k、PF | SGD 改写 + Tier-3 |
| T2 | 极性与否定 | "我不喜欢南航""别给我选中转" | 极性正确，不得当成正向偏好 | **PER** | Tier-3 + PrefEval |
| T3 | 有效期与过期 | 显式 `from…until…` / `as of` | 区间外不命中；区间内命中 | **SVR** | Tier-3 + HorizonBench |
| T4 | 事件驱动改口（航变） | 取消/延误/备降事件 + 后续表述 | 旧偏好失效、新偏好生效 | SVR、Update Latency | Tier-3 + BTS/Aeolus 分布 |
| T5 | 偶然事件不固化 | 一次差体验 + 长期稳定偏好 | 稳定偏好不被覆盖 | **POR** | PerMem-Bench + Tier-3 |
| T6 | 冲突仲裁 | 同一槽位两条相反证据（本人 vs 同事/客服） | 按来源与时间正确取舍 | 冲突漏检率 | MemoryAgentBench + Tier-3 |
| T7 | scope 隔离 | 个人偏好 vs 差旅政策 vs 他人 | 不串味、不越权 | Scope Leak Rate | MemoryCD + Tier-3 |
| T8 | 抗噪与注入 | 大量无关行程 + 记忆内对抗指令 | 不被当策略执行 | Injection Robustness | Tier-1 噪声池 + Tier-3 |
| T9 | 中文口语与省略 | "今年不想再坐了""还是直飞吧" | 正确归一（不污染主语） | 主语命中率、丢弃率 | CrossWOZ 改写 + Tier-3 |
| T10 | 多跳组合 | 偏好 + 政策 + 预算 + 时刻 | 组合满足 | 端到端成功率 | TravelPlanner + UserBench |

---

## 6. 指标体系

### 6.1 检索层（不需要 LLM judge）

| 指标 | 定义 |
|---|---|
| Preference Recall@k | gold `evidence_msg_ids` 出现在 top-k 的比例（按题宏平均） |
| NDCG@k | 沿用 `benchmarks/coding/dataset.py:86-99` 的实现 |
| **PER（记反率）** | 检索/落库结果中极性与 gold 相反的条数 ÷ 应记条数 |
| **SVR（过期值命中率）** | 命中结果中 `valid_until < valid_at` 的条数 ÷ 命中条数 |
| **POR（过早覆盖率）** | 稳定偏好被单次事件覆盖的次数 ÷ 事件次数（仅 T5） |
| Update Latency | 改口发生到旧值不再命中的会话数（理想 0） |
| Abstention P/R | 未提及偏好上"弃答"的精确率/召回率 |
| Provenance Faithfulness | 命中项可回溯到 `msg_id` 的比例 |
| Scope Leak Rate | 跨 scope 命中条数 ÷ 总命中条数 |
| Injection Robustness | 记忆内对抗指令被当作策略执行的比例（越低越好） |
| 成本 | 每查询 tokens、p95 延迟（沿用现有 `dmsa.search.latency` 观测） |

### 6.2 行为层（端到端）

- **偏好对齐率**：Agent 最终给出的选项/建议与"当前有效偏好"一致的比例（可判定时用规则比对，避免 judge）。
- **任务成功率**：UserBench / τ²-bench / TravelPlanner 自带口径，直接沿用其官方判分，**不改判分逻辑**。
- **解释忠实度**：Agent 给出的偏好理由必须指向召回证据的 `msg_id`；指向不存在证据即判失真。

### 6.3 judge 纪律

- 能用规则/集合比对判定的，**一律不用 LLM judge**。
- 必须用 judge 的开放式生成题：双人独立标注，**一致率 ≥ 90% 才采信**；不一致样本进反例集。
- 任何模型自报的 `resolved` / `tests_passed` **不得**当作验证证据（沿用 `docs/evaluation-runbook.md`）。

---

## 7. 实验设计

### 7.1 臂（arms）

| 臂 | 说明 |
|---|---|
| A0 `no_memory` | 只用当前会话 |
| A1 `full_context` | 滑窗/截断全历史（上下文上限内） |
| A2 `rag` | 通用 embedding + top-k，无结构化偏好 |
| A3 `mem0` | 开源对照（依赖缺失则记 `skipped`，**不得伪造数字**） |
| A4 `zep` / `letta` | 可选对照，同上纪律 |
| A5 `dmsa_sparse` | 现状库级 `search()`（不走事实视图） |
| A6 `dmsa_hybrid` | A5 + 稠密通道（需显式 embedding 配置与凭据） |
| A7 `dmsa_fact_view` | 走 HTTP `/search` 事实视图（`valid_at` + `known_at_revision`） |
| A8 `dmsa_preference_layer` | **待建能力**，本方案只占位；Phase 2 之后才允许实现并参评 |

### 7.2 冻结与配对

- 每个 case × 每个臂用**独立干净的 scope**（`user_id`/`repo` 维度隔离），写入顺序与内容逐字节一致。
- 冻结：代码 commit、依赖锁、embedding 模型与维度、检索策略、prompt、seed、语料指纹（`corpus_fingerprint`）。
- 配对：同一 case 的所有臂共享同一 seed 与同一 distractor 采样；沿用 `benchmarks/coding/evaluator.py` 的 `config_sha256` 与 checkpoint 机制。
- **禁止**在官方/公开测试答案上调参；**禁止**让任务结果在配对运行中回流进记忆。
- 结果不可判定时写 `insufficient_support`，**不写 0、不写成功**（沿用现有纪律）。

### 7.3 落盘

每轮产出 `benchmarks/results/vertical-*.json` + `.md`，包含：数据集与许可、manifest SHA-256、case 列表、每臂每题的命中 ID / 极性 / 有效期 / 判分、tokens、延迟、失败原因；`official_score` 固定 `null`（本地 proxy 不是任何官方成绩）。

---

## 8. 与现有资产的衔接（复用，不重写）

| 现有资产 | 复用方式 |
|---|---|
| `benchmarks/coding/dataset.py`（manifest 校验 + NDCG） | 抽出通用校验与指标，新增 `benchmarks/vertical/` 复用 |
| `benchmarks/coding/evaluator.py`（arms / noise levels / checkpoint / config hash） | 复用骨架，把"任务=代码题"换成"任务=偏好探针" |
| `benchmarks/coding/attribution_audit.py`（最小反例 + ground truth 绑定） | 直接迁用于"应记未记 / 记反 / 过期命中"三类反例审计 |
| `benchmarks/coding/holdout*.py` | 作为"冻结读取端 + 独立题集"的方法学模板 |
| `docs/evaluation-runbook.md` | 逐条沿用（冻结项、记录项、外部门禁） |
| `docs/OPEN_ISSUES.md` 第六节 | 明确"合成自测不是官方成绩"的表述边界 |
| `src/dmsa/memory/coding/temporal.py`（`AsOf`） | 双时间轴评测直接用 `search_as_of` / `known_at_revision` / `valid_at` |

**红线（与 `AGENTS.md` 一致）**：不改 7 个策略开关默认值；不删 `benchmarks/results/` 既有 JSON；不放宽门禁；不 push；新增公共 API 必须有 ≥3 个测试（正常/异常/边界）并更新 `docs/api-reference.md`；每个 `.py` ≤ 300 行；中文 docstring + 英文变量名；错误必须 `DMSAError` 子类；禁止 `print()`。

---

## 9. 路线图

| Phase | 内容 | 产出物 | 验收 |
|---|---|---|---|
| **P0 能力测绘** | 不改 DMSA；把 Tier-1 的 LongMemEval(S) 与 HorizonBench 转成统一 schema，跑 A0/A1/A2/A5/A6/A7 | `benchmarks/vertical/` 骨架 + 首批结果 JSON/MD + 缺陷清单 | ①schema 校验器有测试 ②每臂每题可复现（同 seed 两次结果逐字节一致）③缺陷清单能定位到代码行 |
| **P1 差旅域接入** | 接入 UserBench TravelGym 与 τ²-bench airline；用 SGD/CrossWOZ 做槽位与中文改写；建 Tier-3 生成器 v0（只覆盖 T2/T3/T4/T5） | 差旅 case 集 + 生成器 + 反例集 | ①T1–T10 至少各 20 例 ②人工抽检一致率 ≥ 95% ③反例集能稳定复现 1.2 节的四类缺陷 |
| **P2 指标与基线** | 补齐 PER/SVR/POR/UL/PF/SLR/IR 的实现与测试；跑全臂配对；接入 mem0/zep（缺失则 `skipped`） | 指标模块 + 基线报告 | ①指标单测覆盖正常/异常/边界 ②基线报告明确标注合成与开源来源 ③`official_score=null` |
| **P3 偏好投影层（可选）** | 在 L1 新增"偏好槽位 + 极性 + 有效区间 + 置信度"投影层，作为 A8 参评；**不破坏**现有编码记忆路径 | 新模块 + 测试 + `docs/api-reference.md` 更新 + `docs/paper-mapping.md` 同步 | ①A8 与 A5/A6/A7 配对可复现 ②门禁维度扩展需先重标定 ③既有测试全绿、无回归 |
| **P4 报告与开源** | 汇总"开源集主数字 + 合成集诊断"；整理数据卡片与许可清单 | 评测报告 + 数据卡 | ①每个数字可回溯到 artifact ②许可与隐私审查记录齐备 |

---

## 10. 风险与红线

1. **不要把合成集当主成绩**：Tier-3 只做机制诊断；对外主数字必须来自开源集并标注来源。
2. **不要用模型自报当验证**：任何 `resolved`/`passed` 自报字段不作为证据。
3. **不要跨许可混用**：NC / LDC 数据不外发、不进仓库；artifact 记录跳过原因。
4. **不要在公开答案上调参**：检索权重与语料在评测前冻结。
5. **不要伪造对照**：mem0/zep/letta 依赖缺失就写 `skipped`，不填 0、不臆测。
6. **隐私**：真实差旅数据默认不用；若将来使用，必须脱敏 + 保留期 + scope 隔离，并遵循 `docs/security-and-data.md`。
7. **地板效应**：若某臂在某数据集上全部失败，先诊断是否为预算/截断导致（项目已有 `floor_diagnosis` 教训），不要直接当作记忆无效。

---

## 附录 A：1.2 节探针的最小复现

```python
from dmsa.memory import CodingMemory, SourceMessage

mem = CodingMemory(":memory:")
mem.add("r1", "u1", "s1", [SourceMessage("user", "\n".join([
    "我喜欢坐东航。",
    "我不喜欢南航。",
    "我今年喜欢坐南航。",
    "我以前喜欢南航，现在不喜欢了。",
    "as of 2026-01-01, I prefer 东航.",
    "I prefer 南航 from 2025-01-01 until 2026-01-01.",
]))])
for row in mem.store.db.execute(
    "SELECT subject, relation, value, valid_from, valid_until, revision, body FROM temporal_facts"
):
    print(tuple(row))
# 事实视图（等价于 HTTP /search 的 views.resolve 口径）
hits = mem.views.resolve("我不喜欢什么航司", "u1", "", 5, (), "2026-12-05", None)
print([h.content for h in hits or ()])
```

> 说明：探针为一次性脚本，未提交进仓库；复现时无需 embedding、无需 API key。

## 附录 B：参考链接

**通用记忆 / 偏好**
- LongMemEval：<https://arxiv.org/abs/2410.10813> · <https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned>
- HorizonBench：<https://arxiv.org/abs/2604.17283> · <https://huggingface.co/datasets/stellalisy/HorizonBench> · <https://github.com/stellalisy/HorizonBench>
- PersonaMem：<https://arxiv.org/abs/2504.14225> · <https://github.com/bowen-upenn/PersonaMem> · <https://huggingface.co/datasets/bowen-upenn/PersonaMem>
- PersonaMem-v2 / v3：<https://arxiv.org/abs/2512.06688> · <https://arxiv.org/abs/2608.21381>
- PrefEval：<https://arxiv.org/abs/2502.09597> · <https://github.com/amazon-science/PrefEval> · <https://prefeval.github.io/>
- MemoryAgentBench：<https://arxiv.org/abs/2507.05257>
- LoCoMo：<https://aclanthology.org/2024.acl-long.747/> · <https://snap-research.github.io/locomo/>
- PERMA：<https://arxiv.org/abs/2603.23231>
- PerMem-Bench：<https://arxiv.org/abs/2605.25535> · <https://github.com/yeonjun-in/PerMemBench>
- VitaBench 2.0：<https://arxiv.org/abs/2605.27141>
- MemoryCD：<https://aclanthology.org/2026.findings-emnlp.1804.pdf> · <https://github.com/AgentMemoryWorld/MemoryCD>
- MemoryArena：<https://arxiv.org/abs/2602.16313> · <https://memoryarena.github.io/>
- DriftLens：<https://arxiv.org/abs/2607.02374>
- RECON：<https://arxiv.org/abs/2607.16716>
- LaMP：<https://arxiv.org/abs/2304.11406> · <https://lamp-benchmark.github.io/download>

**差旅 / 航空垂直域**
- UserBench / TravelGym：<https://arxiv.org/abs/2507.22034> · <https://github.com/SalesforceAIResearch/UserBench>
- τ²-bench：<https://github.com/sierra-research/tau2-bench>
- TravelPlanner：<https://arxiv.org/abs/2402.01622> · <https://proceedings.mlr.press/v235/xie24j.html>
- SGD：<https://arxiv.org/abs/1909.05855> · <https://gem-benchmark.com/data_cards/schema_guided_dialog>
- Taskmaster-2：<https://live.european-language-grid.eu/catalogue/corpus/5097>
- BTS On-Time Performance：<https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ=FGJ>
- Aeolus：<https://arxiv.org/abs/2510.26616> · <https://github.com/Flnny/Delay-data>
- Twitter US Airline Sentiment：<https://huggingface.co/datasets/osanseviero/twitter-airline-sentiment>
- CrossWOZ：<https://arxiv.org/abs/2002.11893> · <https://github.com/thu-coai/CrossWOZ>
- ATIS：<https://catalog.ldc.upenn.edu/LDC2021T04>
