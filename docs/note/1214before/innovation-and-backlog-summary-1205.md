# hermetic-dmsa 创新点与待开发事项总结

**日期**：2026-12-05
**依据**：当前工作区代码（`src/` 174 个 .py、`benchmarks/` 118 份结果、`tests/` 905 项）、`docs/` 全部算法与问题文档、根目录 `OPTIMIZATION_MASTERPLAN.md`（44 轮）、以及 2026 年外部工作检索。
**口径**：本文所有"已实现/未实现/数字"都能回到具体文件；外部对比只用于判断新颖性边界，不作为本项目成绩。

---

## 摘要（三句话）

1. **系统完整性高、创新点真实但收益为零、工程可靠性达标**：字段级归因与判别性检索已在代码里跑通并接进 Add/Search 主链路，`mypy src` 零问题、`ruff src` 全过、905 项测试通过；但所有独立评测的整题净增都是 0 或来自同一道题，RSI 门禁连续给出 `rejected` / `insufficient_support`。
2. **距离"论文发表标准"缺的不是想法，是三类证据**：跨仓独立样本、机制层面的消融（区分"证据变多"与"证据更有区分力"）、以及与 2026 年已占位工作的边界声明——尤其是 provenance 审计这条赛道已被 AuditEval/BPMA 抢先。
3. **最划算的下一步不是继续加检索机制，而是先证伪"记忆没用"这个结论**：当前 4B 解题器在 64 组配对里基线通过数为 0，很可能是 harness/求解器瓶颈而非记忆瓶颈（外部已有同类评测被证明"测的是上下文窗口成员关系而非检索"，修好后 40%→76%）。

---

# 第一部分 · 独立成熟度评估

> 本部分不预设任何待提升清单，只按"成熟 / 独有创新 / 可发表"三个标准独立打分。

## 1.1 系统完整性：**基本完整（★★★★☆）**

| 维度 | 事实 | 证据 |
|---|---|---|
| 分层架构落地 | L0 pmd / L1 memory / L2 gradient / L3 toolbp / L4 mcp_server / L5 integrations 六层齐全，`memory/kernel/` 已作为新内核接入 | `src/dmsa/` 目录；`kernel/` 9 模块 1253 行 |
| 写入链路 | HTTP Add → `add_guarded` → 准入判定 → 切片/锚点/观测索引 → `publish_episode` 字段级成卡 → 同事务发布 revision | `storage_write.py:171`、`admission.py`、`kernel/provenance.py` |
| 检索链路 | 精确词 / FTS / 子串 / 锚点 / dense 多路 RRF → 判别与条件观测调分 → 信任乘子与淘汰过滤 → 预算装包 | `retrieval.py`、`packing.py`、`evidence_pack.py` |
| 治理能力 | 写入门控 5 种判定、信任模型（曝光/确认/反驳/验证 + 30 天半衰期）、遗忘淘汰与恢复、团队作用域与写冲突仲裁、条目级因果归因 | `admission.py`、`trust.py`、`governance.py`、`teams.py`、`gradient/attribution.py` |
| 扩展能力 | 多跳（≤3 跳）、召回解释、程序性记忆、合并与跨仓迁移、稠密混合重排、时序 as-of、文本别名/临时事实、图片 OCR 裁图 + Windows OCR 回退 | `multihop.py`、`recall_service.py`、`procedures.py`、`generalize.py`、`hybrid.py`、`temporal.py`、`adapters/{text,media,windows_ocr}.py` |
| 交付形态 | stdio MCP + HTTP 服务 + Docker Compose（competition / frozen-policy / secrets）+ 5 个 Agent 集成 + inspect CLI + mkdocs 文档站 | `mcp_server/`、`deploy/`、`integrations/`、`inspect/`、`.github/workflows/` 4 条 |

**结论**：这不是 demo，是一套能部署、能审计、能回滚的记忆服务。缺口集中在"能力默认关闭"和"规模未验证"，不在"功能缺失"。

## 1.2 技术创新性：**有真创新点，但新颖性边界正在被 2026 年的工作侵蚀（★★★☆☆）**

### 1.2.1 代码层面已确认成立的三点

**① 字段级"哪个测试验证了哪次修改"（最硬）**
`kernel/provenance.py` 在写事务内把每条经验卡的验证状态绑定到**两个字符区间**：补丁的 `[start,end)` 与测试的 `[start,end)`，写入 `evidence_fields(scope, card_id, field, source_chunk, start, end)`。同一 patch_key 上后来的测试失败会把旧卡置 `closed`、把 `chunks.outcome` 改成 `superseded`，并插入一条 `field='invalidation'` 的证据行；`episode_versions` 与 `memory_lineage` 的 `SUPERSEDED_BY` 保留取代链。旧库首次打开时 `migrate()` 按原版序重放全部有原文的会话。

配套的 `adapters/verification.py` 解决了"哪个测试配哪个补丁"的判定：按路径维护本轮最近一次修改，具名测试必须能唯一定位路径，同消息匿名通过只能关联唯一待测修改，用户消息开启新一轮，`PREDICTION` 正则排除"应该会通过"这类预测句。

**② 把"误用旧经验"变成可归因对象（判别性检索）**
`kernel/selector.py::discriminate` 不是找相似，而是找**同一检查在同一阶段、两种不同补丁下结果相反**的历史证据：12 个种子 → 沿 `calls_at/frame_at/defines_at` 有类型边两跳 → ≤12 张可见成功卡 → ≤48 条字段证据 → ≤24 个原文切片，要求 `patches[other] != patches[card]` 且 `opposite != state` 且两侧各自结果唯一。
`kernel/observations.py::condition_notes` 做控制变量法配对：要求 `sum(left[k] != right[k] for k in left) == 1`，差 0 或差 ≥2 都放弃；并显式排除假设句、否认句、撤回句。

**③ 可证伪的实验纪律（审稿人最看重）**
门禁按整题翻转（`candidate_exit==0` 减 `baseline_exit==0`）而非代理指标；跨仓 bootstrap 取 2.5% 分位作下界；样本不足直接返回 `insufficient_support` 而不是"通过"。`release.py` 另设 Feature 两条件各 2pp 退步上限。

### 1.2.2 新颖性边界：**两点必须诚实收缩**

| 你的主张 | 2026 年已占位的工作 | 边界结论 |
|---|---|---|
| "记忆系统的 provenance 普遍缺失，我们测出发生率" | **AuditEval / BPMA**（Vidrih 2026, Zenodo 21654958）已分析 **12 个**记忆系统，提出五类 provenance 查询（origin / supersession / attribution / belief-at-time / contamination），破坏式更新存储得 19.2% / 19.2% / 100% / 38.1% / 0%，并开源 Memora | **"跨系统 provenance 审计"这个题目已被占**。你只能主张更窄的、代码记忆特有的那一层：**验证测试 ↔ 补丁的字段级绑定正确率**，且必须与 BPMA 的记录级五类查询明确区分 |
| "多阶段错误归因（写入/检索/回答哪层出错）" | **MemTrace / MemTraceBench**（2610.04838）已建 1514→160 个系统相关失败案例，指标为 ETA（错误类型准确率）与 OIA（错误操作 ID 命中率） | 撞车。你的差异化只能是"归因对象是补丁与测试的字符区间"，不是"能分阶段归因" |
| "证据链比结论更有用" | arXiv 2611.14320：带证据链 90.2 / 无记忆 79.5 / 只给结论 87.0；52% 失败源于跟随记忆，20% 是记忆本身写错 | 结论方向一致，**不能当原创**；但它的口径是"归因"而非因果，可用来支撑你的动机 |
| "给经验标适用条件""写入 propose-verify-commit""反事实验证效用""分层记忆" | BASM / CAVE-Mem / EGMemory / MemCredit / MSCE 等 | 均为红海，只能作为工程能力陈述 |

**仍然独占的窄口子**：字段级、补丁与测试双锚点、可 supersede/invalidate、且在检索侧主动寻找"能区分两种根因的相反观察"。这个组合在 2026 年公开工作里我没找到等价物——但它目前**收益为零**（见 1.3）。

## 1.3 实验与评估支撑：**最软的一环（★★☆☆☆）**

### 1.3.1 全部独立评测的真实数字

| 结果文件 | 规模 | 结论 |
|---|---|---|
| `public-code-cycle2.json` | 128 cases / 64 配对 | `status=rejected`，`chosen=fixed`，`bug_net=2`，`lower=0.0`，`feature_lower=0.0`。救回 2 次**全部来自同一道题**（`attrs/af9c510`，relevant + noisy 各一次），126 次 unchanged |
| 同上 · 判别器 | 48 次非 fixed 臂执行 | `triggered=24`，但 **128 条里 `notes>0` 为 0**——判别器进入算法却从未产出可用判别证据 |
| 同上 · 对照 | `holdout_controls` | `none` / `control` / `new-old` 三组均为 62 失败 2 通过；`old-new` 64 全失败。**说明通过与否几乎不由证据决定** |
| `independent-cohort.json` | 8 配对 | 四子项全部 `rescued=0 harmed=0`，`oracle="missing_human_label"`，`release=insufficient_support` |
| `combined-cohort-gate.json` | 12 配对 | 四子项全部 0 救回 0 带坏，`insufficient_support` |
| `public-frozen-fresh.json` | 每组 28 次执行 | `first_json=14`、`applicable=6`、**`passed=0`**；`named` 组 `triggered=8` 但 `notes=0`；`retrospective_gate=rejected` |
| `public-applicability-holdout.json` | 64 plan | `rescued=0 harmed=0 net=0` |
| `public-noisy-bug-gate.json` | 12 配对 | `insufficient_support` |

**最关键的一个数**：cycle2 的 8 个切片里，`baseline_pass` 全部为 0，`candidate_pass` 只有 2。也就是说 **4B 解题器在这批题上基线就是 0/64**。在这种地板上，任何记忆机制的收益都无法被测量——这不是"记忆没用"的证据，而是"测量工具没有分辨率"的证据。

### 1.3.2 外部证据支持这个诊断

- **"What the Score Measured: Failure Attribution in an Agent Memory Evaluation"**（Zenodo 22980060）：一个记忆基准在三个 reader 上都得 36%/40%/40%，外部审计发现两条检索路径在被测条件下是**惰性的**，基准实际测的是"上下文窗口成员关系"；修好 harness 后同样问题变成 36%/48%/76%，单变量对照把一个 reader 从 40% 拉到 76%。
- **Reglos**（2611.06049）：在它追查的失败里，**31% 的所需证据本来就在上下文里**——是 harness 失败，不是记忆失败。
- 官方榜：hermetic-dmsa 第 18，56%（168/300）；MemoraX 第 1，68%（204/300）。Relevant Feature 36/51=70.59% 并列第 3，但 Relevant Bug 51/99=51.52%，与 Feature 差 19.07pp。

### 1.3.3 评测方法论本身是资产

`benchmarks/coding/` 有约 110 个脚本、118 份结果，覆盖父版本预检、冻结提交链、公开快照恢复、跨仓隔离、旧测试守卫、行为重放、逐题回执。这套"可回放、字段级可审计"的评测框架在同类工作里确实稀缺——**它的价值可能高于算法本身**。

## 1.4 工程可靠性：**达标（★★★★☆）**

| 检查项 | 本次实测结果 |
|---|---|
| `mypy src` | **Success: no issues found in 174 source files** |
| `ruff check src` | **All checks passed** |
| `ruff check src tests benchmarks` | 11 项，**全部在 `benchmarks/`**（`bench_sga_conflict.py` 5 项、`bench_toolbp.py` 4 项、`common.py` 2 项）。文档记录的"28 项历史问题"已降到 11 项 |
| `pytest tests` | 905 项收集。默认临时目录下两个可疑项单独重跑**均通过**；改用工作区内 `--basetemp` 时出现 2 项失败（`test_coding_selftest.py::test_http_selftest_solves_from_retrieved_evidence`、`test_portable_contracts.py::test_real_pytest_failure_is_distinct_from_a_source_expectation`）——**属于临时目录位置敏感，不是代码回归，但需要修** |
| 覆盖率门禁 | `pyproject.toml` 配置 `--cov-fail-under=80` |
| 单文件行数 | 174 个文件中 **3 个超过 300 行**：`errors.py` 303、`adapters/media.py` 302、`coding/storage_queries.py` 302 —— 违反 AGENTS.md 硬规范 |
| 性能（本地合成） | `masterplan-local.json`：baseline `add_100_p95=9.399ms` / `search_p95=7.23ms`；candidate `9.665ms` / `7.522ms`。开销可忽略 |
| 事务与恢复 | staged → searchable revision、幂等键、manifest/outbox 恢复；明确不伪称跨库 ACID |
| 安全边界 | 单一 API key 授权全部 `user_id`（`user_id` 是分区不是认证主体）；SQLite/Qdrant 无应用层加密；召回内容可能含对抗指令 |

## 1.5 主要短板（按"是否阻断发表"排序）

| # | 短板 | 阻断级别 | 事实 |
|---|---|---|---|
| S1 | **地板效应：解题器基线 0/64** | 致命 | 记忆收益不可测量。外部已有同类基准被证明测错对象 |
| S2 | **判别证据产出为 0** | 致命 | 128 次执行 `notes>0` 为 0；`observation_weight` / `slot_packing` / `history_chain` / `applicability` / `relation_window` / `lineage_window` / `verification_weight` **全部默认 0** |
| S3 | **跨仓样本量不足** | 致命 | 独立队列 8 配对、合并门禁 12 配对，均 `insufficient_support`；`oracle` 字段为 `missing_human_label` |
| S4 | **新颖性边界被侵蚀** | 高 | provenance 审计（AuditEval）、多阶段归因（MemTrace）已占位 |
| S5 | **机制消融缺失** | 高 | 缺少"同源等长但无区分力的证据"对照臂，无法把收益归给"区分力"而非"证据变多" |
| S6 | **能力与默认值不一致** | 中 | 7 个策略开关默认 0，文档当作卖点写 |
| S7 | **规模未验证** | 中 | `dense_scan_limit=10000` 有界精确扫描；Qdrant ANN 为可选路径；1.8B token 未压测；302,143 切片 / 153,234 条不同正文，原文永不删 |
| S8 | **规范违例与工程债** | 低 | 3 个文件超 300 行；benchmarks 11 项 ruff；2 项测试对临时目录位置敏感 |
| S9 | **安全不是多租户** | 低（已声明） | 单 key 跨全部 scope；共享环境需自行加认证网关 |

---

# 第二部分 · 记忆系统性能与可靠性提升方向

> 本部分回答：如何提升检索与写入性能、如何减少噪音记忆、如何提升可信度 / 可检索性 / 实际可用性。每条都标注当前代码位置与外部参照。

## 2.1 写入侧：性能与噪音治理

### 2.1.1 写入性能

**现状**：`add_100_p95 ≈ 9.4ms`（100 条短消息，稀疏 CPU，本地合成）。全部确定性规则、不调 LLM，便宜可复现无幻觉。

**可提升方向**

| 方向 | 现状问题 | 建议做法 | 参照 |
|---|---|---|---|
| 抽取与索引分离 | `storage_write.py` 在同一事务内做切片、锚点、观测索引、成卡 | 抽取移到锁外（总案 3.2 伪代码已设计），事务内只做 append + publish | — |
| 稠密通道异步化 | 已有 outbox 与降级写入（`DEGRADED_EMBEDDING` / `DEGRADED_VECTOR_INDEX`） | 正式 ACK 只承诺已可见视图；未就绪通道显式降级计数，不静默 | TierMem 的"索引先选、贵表示后加载" |
| 会话尾部增量索引 | `migrate()` 需重放全部会话 | 只按新增事件与受影响 session 尾部更新，CAS 水位 + 可重复回填 | — |
| 存储去重 | 302,143 切片仅 153,234 条不同正文 | 内容哈希共享向量（已做），但**来源实例与有效期必须独立保存**，不能因去重丢 provenance | — |

### 2.1.2 减少噪音记忆（最高收益方向之一）

**现状**：只有一道词集 Jaccard 门控（`admission_similarity=0.95`），判定为 `novel / idempotent / empty_content / redundant / conflict_candidate`。

**缺口与建议**

1. **一次性过滤不够，验证信号必须贯穿生命周期。**
   MemGuard（2608.21867）的核心发现：只在 admission 做一次性过滤，无法治理"已误接收且继续活跃"的记录。它的做法是给每条候选附 `reward / confidence / label / uncertainty`，在 activation、retrieval、conflict resolution、merge、summary、archive 全程复用；full vs verifier-only 在 Qwen Plus 上为 67.4/63.7、83.6/79.8、58.4/52.0、51.8/46.8。
   → **DMSA 已有 `trust.py`（曝光/确认/反驳/验证 + 30 天半衰期），但 `trust_weight=0.02`，几乎不参与排序。** 应把信任从"记录"升级为"状态"，并让它进入冲突处理、合并、淘汰与装包，而不只是排序乘子。

2. **过期记忆必须显式撤销，而不是靠降权。**
   TEPA（2608.07429）把 validity 建模为一等状态：同键新证据与活跃先例冲突时**撤销**旧先例，保留已撤销历史供审计与重激活。在完全反转场景下，append-only 与 last-write-wins 都**低于无记忆基线**（0.210 / 0.210 vs 无记忆 0.309 vs TEPA 0.950）。
   → DMSA 的原文是 append-only，supersede 只作用在 `[episode]` 卡层。应把"同键有效性替换"扩展到观测与事实层，并提供 re-promote 通道。

3. **跨语言 / 跨表述语义去重缺失。**
   当前 Jaccard 词集（英文按词、中文按二元字组）无法识别"Surge 代理配置：访问 N 必须分流至新加坡节点"与"Surge proxy routes N through a Singapore node"是同一条。零依赖约束下可先做标识符归一 + 数字/路径骨架化；语义判重作为可选视图。

4. **临时噪音识别缺失。**
   "刚才 ping 了一下延迟 20ms"这类瞬态内容当前会落库。可用确定性特征拦截：命令/调试输出模式、无路径无符号无测试引用、长度与信息密度阈值。

5. **写入门控应留下可审计的拒绝分布。**
   现在只留 `AdmissionDecision`，没有按原因聚合的拒绝率报表。没有拒绝分布，就无法回答"门控到底拦掉了什么"。

## 2.2 检索侧：性能与可检索性

### 2.2.1 检索性能

**现状**：`search_p95 ≈ 7.2ms`（本地合成，热缓存）。`candidate_limit=240`、返回受 `top_k=100` + `max_chars=120000` + `max_tokens=32000` 共同约束。

| 方向 | 现状问题 | 建议 |
|---|---|---|
| 稠密通道非 ANN | `dense_scan_limit=10000` scope 内有界精确扫描 | 明确两条路径的规模边界并压测；Qdrant ANN 路径需要与 SQLite 精确扫描做同题对照，而不是默认关掉 |
| 判别与条件观测的额外查询 | `discriminate` 最多 12 种子 / 2 跳 / 48 节点 / 24 切片；`condition_notes` 扫 24 种子所属会话 | 已有明确上界，**保持有界**；但需记录触发率与实际产出率（现在产出率为 0 却没人看见） |
| 预算分配 | 用 `score_floor_ratio=0.45` / `min_evidence=4` / `per_session_limit=40` / `per_path_limit=12` 控制 | 已有历史教训（曾压到 12 条导致交付量掉到 12%）。任何"省 token"改动必须重查这条 |
| 分层加载 | 无 | TierMem（2602.17913）用"摘要索引 + 不可变原始日志 + 充分性路由器"，在 LoCoMo 上 0.851 准确率（raw-only 0.873）同时**减少 54.1% 输入 token、60.7% 延迟**。DMSA 已有 `chunks`（原文）与 `[episode]` 卡（派生）两层，缺的是"何时升级到原文"的路由器 |

### 2.2.2 可检索性

**现状**：`code_anchors` 只有 `modifies / mentions / defines / test / frame` 五类正则锚点，全部来自轨迹原文显式标记，无调用图、无数据流、无跨文件依赖。

**提升方向**

1. **结构理解从正则升级到 AST。** `kernel/history_chain.py` 已有 Python AST 配对模块内显式 `from … import …` 与直接调用的能力（条件重绑定、同名形参、星号导入、缺失目标均放弃）。应把这套从"历史链专用"提升为"锚点抽取的默认路径"，并保留"无法静态解析即留空"的诚实边界。
2. **缺陷根因因果链。** 榜单上 Relevant Bug 51.52% vs Feature 70.59%，差 19.07pp。要补的是"测试失败 → 栈帧 → 修改点 → 引入版本"这条链，而不是再加一路词面匹配。
3. **多跳的负迁移控制。** `multihop` 用命中证据的路径与符号做扩展词（3 种子 / 8 词 / ≤3 跳）。外部工作（arXiv 2610.10265）指出开放域合并召回在 LongMemEval 上从不超过 0.062——**键位分配才是真瓶颈**。因此多跳必须配"简单题不走多跳"的直达路径，并单独报告多跳带来的负迁移。
4. **检索质量必须分四层报告。** 参照 2610.10265 的处方：存储状态有效性 / 身份消解 / 拒答能力 / 服务延迟，分开量分开报，避免平均分掩盖身份灾难（同名人错归属在 LoCoMo 这类语料里无银弹）。

## 2.3 可信度

**这是 DMSA 最强的一环，也是最该被量化的一环。**

| 机制 | 现状 | 提升方向 |
|---|---|---|
| 字段级 provenance | 已实现（`evidence_fields` 双锚点 + supersede + invalidation） | **缺发生率数据**。应测：多补丁多测试会话里"验证测试 ↔ 补丁"正确绑定率是多少，错绑对最终解题成功率影响多大 |
| 证据等级区分 | 总案已设计三档（进程确实返回 0 / 历史消息写了 passed / 模型推测修好了），代码里 `outcome` 有 `reported_success` / `observed_failure` / `unknown` / `superseded` / `legacy_unverified` | 应把"证据等级"显式暴露到返回内容里，让解题器知道这条是实测还是自述 |
| 预测句排除 | `PREDICTION` 正则（might/should/would/maybe/could/will、预计/应该） | 已有效；应统计它拦掉了多少条 |
| 撤回与否认 | `observations.py` 支持按 ID、结构化字段、口语句、"撤回上一条"四种撤回，且"连续两次撤回上一条不会接着删更早的" | 已相当细致；应测撤回后的误返率 |
| 信任模型 | 有观测驱动信任 + 整日粒度衰减（避免时钟漂移让回放不可复现） | `trust_weight=0.02` 太低；且未进入冲突处理/合并/淘汰 |
| 时序双坐标 | `temporal.py` 提供 revision 与 timestamp 两种 as-of 坐标，过滤在 SQL 层完成 | `storage_write.py` 在有消息时间时直接用、缺失时用 `time.time()`；**毫秒 vs 秒的单位口径需要统一并回填** |
| 召回即不可信数据 | 已在 `security-and-data.md` 声明为设计约束 | 应在返回内容里加显式标记，而不只是文档声明 |

## 2.4 实际可用性

| 问题 | 现状 | 方向 |
|---|---|---|
| 能力默认关闭 | 7 个开关默认 0（`relation_window` / `lineage_window` / `verification_weight` / `observation_weight` / `slot_packing` / `history_chain` / `applicability`） | 每个开关要么给有实测支撑的默认值，要么在文档每处标注"需手动开启" |
| 交付损耗不可见 | 候选 → 入选 → 实际返回 → Answer 可见前缀，四处损耗没有统一报表 | 总案已提出"按候选、入选、实际返回和 Answer 可见前缀四处测同一组锚点"，应落地为常驻指标 |
| 触发率与产出率不透明 | 判别器 `triggered=24/48` 但 `notes=0`，没有常驻告警 | 加"触发但零产出"计数器，作为回归门禁项 |
| 弃答与空包 | `min_evidence=4`，证据缺乏时可返回短包或空集 | 应报告弃答率与空包率，并区分"合理弃答"与"召回失败" |
| 跨仓复用要显式操作 | `scope=user#repo` 硬隔离，跨仓需 `consolidate` + `transfer` | 保持隔离（防串味），但泛化后仍含具体路径/符号的规则会被拒迁——应报告拒迁率 |
| 多租户 | 单 key 跨全部 scope | 已在文档声明。若要走出单机/小团队，需在前面加认证网关，或把 scope 升级为认证主体 |

---

# 第三部分 · 统一创新点与待开发事项

> 本部分融合两份待提升清单（Codex 目标剩余 5 项 + 升级评估的创新点/路线建议），按 **创新点 → 对应问题 → 开发任务 → 优先级 → 验证指标** 组织。

## 3.1 优先级总览

| 优先级 | 事项 | 一句话理由 |
|---|---|---|
| **P0-1** | 修好"地板"：先证明测量工具有分辨率 | 基线 0/64 时一切记忆收益都不可测；外部已有基准被证明测错对象 |
| **P0-2** | 字段级归因审计脚本（跨系统） | 唯一"现在就能做、不依赖 DMSA 变强、且同时喂三条路线"的工作 |
| **P0-3** | 判别器零产出定位与修复 | 24 次触发 0 次产出，是最大的一处"写了但没生效" |
| **P0-4** | 独立样本与针对性噪声补齐 | 8 / 12 配对全部 `insufficient_support`，门禁永远无法通过 |
| **P1-1** | 四子项逐题净增统计 | 没有逐题救回/带坏/无变化，就没有可发布的策略 |
| **P1-2** | 区分力消融（第三臂 vs 第四臂） | 不做这个对照，就无法把收益归给"区分力"而非"证据变多" |
| **P1-3** | 旧测试反馈修题（Codex 剩余第 1 项） | 三组对照已跑但都没修好目标问题，需在更多题上验证 |
| **P1-4** | 写入噪音治理与信任入环 | 门控是一次性的；`trust_weight=0.02` 形同虚设 |
| **P2-1** | RSI 独立发布判断 | 门禁已实现，等 P0/P1 供数 |
| **P2-2** | 文本与多模态基线补强 | 两条赛道只有小规模可运行基线 |
| **P2-3** | 工程收口 | 3 文件超 300 行、benchmarks 11 项 ruff、2 项测试对临时目录敏感 |

## 3.2 逐项展开

### 创新点 A · 字段级"哪个测试验证了哪次修改"

**对应问题**
- S3 跨仓样本不足、`oracle=missing_human_label`
- S4 新颖性边界被 AuditEval/BPMA 侵蚀（记录级五类查询已占位）
- Codex 剩余第 2 项：同名异义、过时版本、相反条件的干扰与人工最佳历史证据仍缺席
- 归因错配的**发生率从未被测量**——只有 3 个自造反例，没有分布数据

**开发任务**

| # | 任务 | 优先级 | 说明 |
|---|---|---|---|
| A1 | 新建 `benchmarks/coding/attribution_audit.py` | **P0-2** | 对同一批"多补丁 + 多测试"会话，计算 **验证测试 ↔ 补丁 的正确绑定率**。首批对象：hermetic-dmsa + Mem0 + Zep + Letta + A-MEM（`projects/` 已克隆 mem0 / zep / letta；`AML/` 有 27 个竞品目录）。**必须与 BPMA 的记录级五类查询明确区分**，只主张字段级绑定这一层 |
| A2 | 构造 5–8 个已知归因错配的最小反例 | P0-2 | 已有 3 个（总案 1.2 / 5.3 / 13.x）。要求：多补丁、多测试、跨文件、含无关测试通过 |
| A3 | 测错绑对解题成功率的影响 | P0-2 | 同一题、同一解题器、同一预算，只换"正确绑定 vs 错绑"的证据包，测整题翻转 |
| A4 | 把证据等级暴露到返回内容 | P1 | `reported_success`（自述）/ 进程实测 / 模型推测三档显式标注，让解题器可判 |
| A5 | 扩展门禁维度，纳入 provenance 正确性 | P1 | 现在门禁只认 recall/NDCG 与整题翻转；provenance 错绑应作为独立拒绝条件（回归为零） |

**验证指标**

| 指标 | 口径 | 目标 |
|---|---|---|
| 绑定正确率 | 正确绑定卡数 / 多补丁多测试会话生成的卡数，分系统报告 | 先测出真实值，不设目标（这是诊断论文的核心数据） |
| 错绑影响 | 错绑证据包 vs 正确证据包的整题翻转数 | 报告救回/带坏/无变化 |
| provenance 回归 | 发布前最小反例集失败数 | **必须为 0** |
| 预测句拦截率 | `PREDICTION` 正则拦掉的验证行占比 | 报告即可 |

**为什么这条路最划算**：不需要 DMSA 变强，不依赖 2/64 的地板，能同时产出①诊断论文核心表 ②自己系统的真实发生率 ③可公开评测集。

---

### 创新点 B · 判别性检索（从"找相似"到"找能分辨的"）

**对应问题**
- S2 **判别证据产出为 0**：`triggered=24/48` 但 128 条 `notes>0` 为 0
- S5 缺"同源等长但无区分力"的对照臂
- S6 开关默认关闭：`observation_weight` / `slot_packing` / `history_chain` / `applicability` 全为 0
- Codex 剩余第 3 项：四个子项逐题净增未统计

**开发任务**

| # | 任务 | 优先级 | 说明 |
|---|---|---|---|
| B1 | 定位判别器零产出的原因 | **P0-3** | 逐条追踪 24 次触发：卡是否可见？`patches[other] != patches[card]` 是否成立？`len(verdicts[...]) == 1` 是否成立？`CHECK` 正则是否匹配到完整 pytest nodeid？`VERDICT` 是否唯一？**先出诊断表，再改代码** |
| B2 | 扩展判别证据的来源类型 | P0-3 | 现在只认"完整 pytest nodeid + 单一 PASSED/FAILED 行"。应覆盖：参数化用例、断言展开、退出码、`0 failed` 归一化（`verification.py` 已做 `0 failed` 剔除，判别侧未同步） |
| B3 | 四臂对照实验 | **P1-2** | 臂1 相似修复摘要 / 臂2 同一修复 + 适用条件 / 臂3 同一修复 + **能区分两个解释的历史测试** / 臂4 同一修复 + 同源等长但**不能区分**的测试。**臂 3 与臂 4 打平即证明不了区分力** |
| B4 | 逐题净增统计 | **P1-1** | 分别统计 Relevant/Noisy 的 Bug Fix 与 New Feature：救回、带坏、无变化。现在 `independent-cohort.json` 有 `summary` 字段但样本只有 2 |
| B5 | 给开关有实测支撑的默认值 | P1 | 7 个默认 0 的开关，逐个用配对回放定值；无支撑的标注"需手动开启" |
| B6 | 触发-产出率常驻指标 | P1 | `triggered` / `notes>0` / `prefix_changed` / `delivered` 四级计数进回归门禁 |

**验证指标**

| 指标 | 口径 | 目标 |
|---|---|---|
| 判别证据产出率 | `notes>0` 次数 / `triggered` 次数 | 从 0 提升到可解释的水平；**若仍为 0，判别器应默认关闭并如实记录** |
| 四臂净增 | 臂3 − 臂4 的整题净增，按仓库分层 bootstrap | 95% 下界 > 0 才能主张区分力 |
| 逐题翻转表 | 四子项 × {救回, 带坏, 无变化} | 完整列出，不只报总数 |
| 预算合规 | 实际输入 token 差异 | ≤ ±5% |

---

### 创新点 C · 可证伪的实验纪律与 RSI 发布门禁

**对应问题**
- Codex 剩余第 4 项：门禁已实现但现有结果 `insufficient_support`，无可发布策略
- S1 地板效应：基线 0/64
- S3 独立确认集缺失

**开发任务**

| # | 任务 | 优先级 | 说明 |
|---|---|---|---|
| C1 | 冻结开发集与独立确认集 | **P0-4** | 在看到答卷前冻结：仓库、父提交、测试、噪声条件、模型、预算。按仓库隔离调参与确认 |
| C2 | 补齐针对性噪声 | **P0-4** | 同名异义、过时版本、相反条件三类干扰；人工最佳历史证据（`oracle` 现在是 `missing_human_label`）。人工挑证据时只看题目前可见材料，修复后测试只交独立裁判 |
| C3 | 修好地板 | **P0-1** | 三条并行：①换更强解题器或提高输出预算（现在 512 token，`first_json` 只有 14/28）②减少补丁格式失败（`applicable=6/28`）③加"证据已到但模型没用"的诊断（参照 Reglos 的 31%） |
| C4 | 扩大独立仓样本 | P0-4 | 现在独立队列 8 配对、合并门禁 12 配对。目标：每子项 ≥16 配对且跨 ≥4 仓 |
| C5 | RSI 发布判定 | **P2-1** | 复用 `release.py`：Bug Fix 净增、干净与加噪 Feature 守住、加噪 Bug 与 token/延迟门槛。通过后生成冻结策略，用比赛启动方式 + 新 user 验证实际加载版本与 `/search` 返回 |
| C6 | 记录"为什么拒绝" | P1 | 每次 `rejected` / `insufficient_support` 都要留下逐题证据或补丁层面的差距定位，而不是只留状态码 |

**验证指标**

| 指标 | 口径 | 目标 |
|---|---|---|
| 跨仓净增下界 | 按仓库→任务分层配对 cluster bootstrap 的 2.5% 分位 | > 0 才可发布 |
| Feature 非劣 | Relevant / Noisy Feature 各自退步 | ≤ 2pp |
| 地板检查 | `baseline_pass` 占配对数比例 | **必须显著 > 0**，否则实验无效 |
| 预算 | Add/Search P95 增量、返回 token 差异 | Add ≤30ms/100 条、Search ≤60ms；token ±5% |
| 独立确认 | 确认集与开发集零重叠 | 强制 |

---

### 创新点 D · 旧测试与历史行为参与纠错

**对应问题**
- Codex 剩余第 1 项：保护器和三组对照已运行，但在已研究的坏补丁上三组都没修好；需在更多题上验证
- 第十六轮已在一道 toolz 题上验证："保留原相等比较，只处理迭代器耗尽"的受限修改通过 28/28 行为检查和独立目标测试，无新增旧用例失败

**开发任务**

| # | 任务 | 优先级 | 说明 |
|---|---|---|---|
| D1 | 在更多题上验证三组对照 | **P1-3** | 普通纠错 / 历史样例与旧断言 / 实际回归反馈。三组固定模型、首稿、可见源码、编辑范围、输出上限，核对实际输入 token |
| D2 | 把纠错接入通用回放入口 | P1-3 | 复用 `benchmarks/coding/regression_retry_trials.py`、`old_test_replay.py`、`old_test_guard.py`、`behavior_check.py` |
| D3 | 受限源码修改的独立评估 | P1 | 只有父版实测、原代码结构和当前故障都支持某个小范围改动时才生成候选。记录触发条件、候选数、额外执行成本、拒绝原因 |
| D4 | 候选先过旧行为检查再交独立裁判 | P1 | 首稿截断、无法应用、旧用例回归、目标未修复、环境错误**分别记录** |
| D5 | 旧测试反馈的适用边界 | P2 | 已有大量负结果（`cattrs-three-retry` 三组均未修好；`public-preservation-retry` 三组均未通过独立目标测试）。应把这些负结果整理成"何时不该用旧测试反馈"的判据 |

**验证指标**

| 指标 | 口径 | 目标 |
|---|---|---|
| 三组净增 | 每组救回 − 带坏 | 报告即可；**不为 0 也不等于机制有效，需在独立题上复现** |
| 旧用例回归 | 父版通过用例的新增失败数 | **必须为 0** |
| 行为检查通过率 | 候选补丁通过的行为探针比例 | 记录（如 toolz 的 28/28） |
| 输入 token 对齐 | 三组实际输入 token | 完全一致 |

---

### 创新点 E · 写入噪音治理与可信度入环

**对应问题**
- 门控是一次性词集 Jaccard，无法治理"已误接收且继续活跃"的记录
- `trust_weight=0.02`，信任模型形同虚设
- 原文 append-only，supersede 只作用在 `[episode]` 卡层
- 跨语言 / 跨表述语义去重缺失

**开发任务**

| # | 任务 | 优先级 | 说明 |
|---|---|---|---|
| E1 | 信任从"记录"升级为"状态" | **P1-4** | 让 `trust` 进入冲突处理、合并、淘汰与装包，不只是排序乘子。先测 `trust_weight` 从 0.02 到有支撑值的配对回放 |
| E2 | 观测/事实层的同键撤销 | P1-4 | 参照 TEPA：同键新证据与活跃先例冲突时撤销旧先例，保留已撤销历史供审计与 re-promote。**注意 TEPA 的警示：append-only 与 last-write-wins 在完全反转场景下都低于无记忆基线** |
| E3 | 门控拒绝分布报表 | P1 | 按 `reason` 聚合拒绝率与被拒内容特征，回答"门控拦掉了什么" |
| E4 | 临时噪音拦截 | P2 | 确定性特征：命令/调试输出模式、无路径无符号无测试引用、信息密度阈值 |
| E5 | 跨语言 / 跨表述去重 | P2 | 零依赖下先做标识符归一 + 数字/路径骨架化；语义判重作为可选视图（会破零依赖，需单独评估） |
| E6 | 时序单位口径统一 | P1 | `temporal.py` 按 Unix 秒解释，`storage_write.py` 直接用消息时间或 `time.time()`；HTTP 接受毫秒。统一 event_ms / ingest_ms / revision，旧库保留原值并回填可判定项 |

**验证指标**

| 指标 | 口径 | 目标 |
|---|---|---|
| 拒绝分布 | 各 `reason` 占比、被拒内容的长度/密度分布 | 完整报表 |
| 过期暴露率 | 检索结果中已被取代的旧值占比 | 参照 2610.10265：不做更新消解时 70.3%，只服务活跃值可清零 |
| 反转场景准确率 | 完全反转条件下 vs 无记忆基线 | **必须不低于无记忆基线**（TEPA 的核心教训） |
| 信任调整的排序影响 | `trust_weight` 变化导致的换位率 | 报告；换位率为 0 判无机制贡献 |
| 淘汰命中率 | `forget` 淘汰条目中确实长期未用且低信任的比例 | 留出集测量 |

---

### 创新点 F · 文本与多模态赛道基线

**对应问题**
- Codex 剩余第 5 项：两条赛道已有小规模可运行基线，但需更完整的事实更新、OCR 与回读对照
- `public-frozen-fresh` 级别的严格对照在文本/多模态上完全缺失

**开发任务**

| # | 任务 | 优先级 | 说明 |
|---|---|---|---|
| F1 | 文本长对话基线 | **P2-2** | 含长期事实、临时例外、别名与后续更正；验证指定日期的答案与原文出处。复用 `benchmarks/coding/temporal_baseline.py`、`track_eval.py` |
| F2 | 事实更新与失效传播 | P2-2 | 显式更正关闭同主体同谓词同作用域且有效期冲突的旧值；撤销强依赖唯一支持边后派生事实转 stale，有独立支持则重算，弱依赖转 uncertain |
| F3 | 多模态三档对照 | P2-2 | 布局相同、数字/版本不同的截图，比较 OCR 文本 / 局部裁剪 / 原图回读，记录字段值正确性与返回字节数。已有 `visual-windows-ocr-fixed.json` 的两张图对照（CODE41 7187→2832 字节、CODE87 7707→3428 字节） |
| F4 | OCR 置信度门槛对齐 | P2 | Windows 系统 OCR 无 Tesseract 的置信度字段，**不应视作同等置信度**。应显式降级标注 |
| F5 | 按已测主要错误做最小改动 | P2 | 每条赛道先完成可运行回放与结果报告，再改 |

**验证指标**

| 指标 | 口径 | 目标 |
|---|---|---|
| 时序准确率 | 当前正确率 / 历史 as-of 准确率 | 分开报告 |
| 失效事实误返率 | 已失效事实被返回的比例 | 越低越好 |
| 无答案误断言率 | 无依据却给出答案的比例 | 越低越好 |
| 细节题准确率 vs 字节 | 等事件等预算下的准确率与返回字节 | 准确率 +5pp 或等准确率下字节 −25% |
| OCR 字段正确率 | 编号/版本字段识别正确比例 | 分档报告，标注 OCR 来源 |

---

### 创新点 G · 工程可靠性与规范收口

**对应问题**
- S8：3 个文件超 300 行（`errors.py` 303、`adapters/media.py` 302、`coding/storage_queries.py` 302）
- benchmarks 11 项 ruff（文档记录 28 项，已降）
- 2 项测试对临时目录位置敏感
- S7 规模未验证

**开发任务**

| # | 任务 | 优先级 | 说明 |
|---|---|---|---|
| G1 | 拆分 3 个超长文件 | **P2-3** | 按 AGENTS.md 硬规范，每个 .py ≤ 300 行 |
| G2 | 修 benchmarks 11 项 ruff | P2-3 | `bench_sga_conflict.py`（RUF100×2、E501、B007、B905）、`bench_toolbp.py`（RUF100×3、B905）、`common.py`（D107、RUF100） |
| G3 | 修临时目录敏感测试 | P2-3 | `test_coding_selftest.py::test_http_selftest_solves_from_retrieved_evidence`、`test_portable_contracts.py::test_real_pytest_failure_is_distinct_from_a_source_expectation`。两处在默认 tmp 下通过、工作区内 basetemp 下失败，应改为不依赖 tmp 位置 |
| G4 | 规模压测 | P2 | `dense_scan_limit=10000` 边界、Qdrant ANN vs SQLite 精确扫描同题对照、1.8B token 压测 |
| G5 | 交付损耗四层报表 | P1 | 候选 → 入选 → 实际返回 → Answer 可见前缀，四处 recall 分别计算 |
| G6 | 能力默认值与文档对齐 | P1 | 7 个默认 0 的开关，逐个给实测支撑值或全面标注"需手动开启" |

**验证指标**

| 指标 | 口径 | 目标 |
|---|---|---|
| `mypy src` | 错误数 | 0（当前 0） |
| `ruff check src tests benchmarks` | 错误数 | 0（当前 11） |
| `pytest tests` | 通过数 / 总数 | 905/905（当前默认 tmp 下通过，工作区 basetemp 下 903/905） |
| 覆盖率 | `--cov-fail-under=80` | ≥ 80% |
| 单文件行数 | > 300 行的文件数 | 0（当前 3） |
| 规模 | 10k / 100k / 1M 切片下的 Search P95 | 报告三条曲线 |

---

## 3.3 明确"不该做"（避免重复投入）

| 方向 | 判断 | 理由 |
|---|---|---|
| ToolBP 接入 Add/Search | 不做 | 编辑 MCP 工具 JSON Schema 的 AST，与"存代码证据、取代码证据"无自然接口 |
| SGA 在线接入 | 不做 | 会把"零依赖 + 确定性"变成"依赖 embedding 服务 + 聚类不稳定"，破坏 `offline-rsi.md` 整条论证 |
| 给每个 chunk 建 PMD 节点 | 不做 | 30 万切片存储与写入成本翻倍，原文已在 `chunks` 表当事实来源 |
| 把"自进化"当对外第一卖点 | 不做 | 目前只有内层 RSI 真跑通，外层只是"比较两个提案器" |
| 把合成 selftest 的 `resolved=1.0` 当官方成绩 | 不做 | 自己出题自己解 |
| 把"跨系统 provenance 审计"当原创 | **不做** | AuditEval/BPMA 已分析 12 个系统并开源 Memora；只能主张字段级绑定这一窄层 |
| 把"多阶段错误归因"当原创 | **不做** | MemTrace/MemTraceBench 已建 1514→160 案例与 ETA/OIA 指标 |
| 在地板未修好前继续加检索机制 | **不做** | 基线 0/64 时新增机制只会增加不可测的复杂度 |

---

## 3.4 建议的执行顺序

```
第 1 步（现在就能做，不依赖任何前置）
  ├─ A1/A2 归因审计脚本 + 最小反例集      → 产出诊断数据，不依赖 2/64
  └─ B1 判别器零产出诊断表                → 找出"写了但没生效"的原因

第 2 步（修好测量工具）
  ├─ C3 修地板（解题器/输出预算/补丁格式）  → baseline_pass 必须显著 > 0
  └─ G3 修临时目录敏感测试                → 905/905 稳定通过

第 3 步（供数）
  ├─ C1/C2/C4 冻结开发集与确认集 + 噪声 + 扩样
  ├─ B3 四臂对照（区分力消融）
  ├─ B4 四子项逐题净增
  └─ D1/D2 旧测试反馈在更多题上验证

第 4 步（决定发布）
  └─ C5 RSI 发布判定 → 通过则生成冻结策略并验证加载，未通过则定位到逐题证据或补丁

第 5 步（并行收口）
  ├─ E1/E2/E3 信任入环 + 同键撤销 + 拒绝分布
  ├─ F1/F3 文本与多模态基线
  └─ G1/G2/G4/G5/G6 工程与规模
```

**一句话**：先花 1–2 周做 A1（归因审计）与 B1（判别器诊断）——这两件都不需要 DMSA 变强，且 A1 同时喂"诊断论文 / 自家发生率 / 公开评测集"三条路线；然后立刻修地板（C3），否则后面所有实验都在测噪声。

---

## 附录 · 证据索引

### 本项目代码位置

| 机制 | 文件 |
|---|---|
| 字段级 provenance（双字符区间 + supersede + invalidation） | `src/dmsa/memory/kernel/provenance.py` |
| 补丁 ↔ 测试配对判定 | `src/dmsa/memory/adapters/verification.py` |
| 判别性检索 | `src/dmsa/memory/kernel/selector.py` |
| 条件观测配对（控制变量法） | `src/dmsa/memory/kernel/observations.py` |
| 历史链 / 行为重放 / 历史测试 | `src/dmsa/memory/kernel/{history_chain,behavior_replay,historical_test}.py` |
| 写入门控 | `src/dmsa/memory/coding/admission.py` |
| 信任模型 | `src/dmsa/memory/coding/trust.py` |
| 检索打分与调分 | `src/dmsa/memory/coding/retrieval.py` |
| 预算装包 | `src/dmsa/memory/coding/{packing,evidence_pack}.py` |
| 策略默认值 | `src/dmsa/memory/coding/models.py`（`SearchPolicy`） |
| 发布门禁 | `src/dmsa/gradient/{release,replay_gate,task_gate}.py` |
| 数据库表 | `src/dmsa/memory/coding/schema.py`（24 张表，含 `evidence_fields` / `episode_versions` / `memory_lineage`） |

### 关键实验结果

| 文件 | 关键数字 |
|---|---|
| `benchmarks/results/public-code-cycle2.json` | 128 cases，`rejected`，`bug_net=2`，`lower=0.0`；救回 2 次同题（attrs/af9c510）；`notes>0` 为 0；`baseline_pass` 全 0 |
| `benchmarks/results/independent-cohort.json` | 8 配对，四子项全 0，`oracle=missing_human_label`，`insufficient_support` |
| `benchmarks/results/combined-cohort-gate.json` | 12 配对，四子项全 0，`insufficient_support` |
| `benchmarks/results/public-frozen-fresh.json` | 每组 28 次，`applicable=6`，`passed=0`，`triggered=8`，`notes=0`，`rejected` |
| `benchmarks/results/public-applicability-holdout.json` | 64 plan，`net=0` |
| `benchmarks/results/masterplan-local.json` | `add_100_p95=9.399ms`，`search_p95=7.23ms`（baseline）；candidate `9.665` / `7.522` |
| `benchmarks/results/visual-windows-ocr-fixed.json` | CODE41 7187→2832 字节，CODE87 7707→3428 字节 |

### 外部参照（2026）

| 工作 | 与本项目的关系 |
|---|---|
| AuditEval / BPMA（Vidrih 2026, Zenodo 21654958） | **抢占**"跨系统 provenance 审计"题目；12 系统、五类查询、19.2%/19.2%/100%/38.1%/0% |
| MemTrace / MemTraceBench（2610.04838） | **抢占**"多阶段错误归因"；1514→160 案例，ETA/OIA |
| What the Score Measured（Zenodo 22980060） | **方法论警示**：检索路径惰性导致基准测错对象，修好后 40%→76% |
| Reglos（2611.06049） | 31% 失败是"证据已在上下文"的 harness 失败 |
| TEPA（2608.07429） | append-only / last-write-wins 在完全反转下**低于无记忆基线** |
| MemGuard（2608.21867） | 验证信号必须贯穿生命周期；full vs verifier-only 67.4/63.7 等 |
| TierMem（2602.17913） | 充分性路由 + 不可变原始日志；−54.1% token、−60.7% 延迟 |
| arXiv 2610.10265 | 生成前三种坏法：过期暴露 70.3%、错归属、迟到；四层评测处方 |
| arXiv 2611.14320 | 52% 失败源于跟随记忆，20% 记忆本身写错；证据链 90.2 / 无记忆 79.5 / 仅结论 87.0 |
| MemScope | ALFWorld 50.75% → 71.64%（自进化记忆架构） |
| EvoMem / EvoArena（2606.13681） | 持续演化环境平均 39.6%，补丁式记忆链级 +3.7% |
