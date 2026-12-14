# hermetic-dmsa 开发状态 · 最新评测结论 · 待开发与优化方向

**撰写日期**：2026-12-08
**口径**：本文只汇总 `docs/note/` 七份 12-05 文档、仓库当前代码与 `benchmarks/results/` 落盘结果；本次撰写**未运行模型、未修改任何代码或结果文件**（临时分析脚本写在系统 Temp 目录）。所有 `official_score` 恒为 `null`，本地数字都是代理指标，不是官方 LLM judge 或竞赛成绩。
**本次实测的三项检查**（2026-12-08，`.venv`）：`pytest tests -q --no-cov` → **2065 passed in 98.01s**；`ruff check src tests benchmarks --output-format concise` → **All checks passed!**；`mypy src` → **Success: no issues found in 234 source files**。

---

## 一、`docs/note/` 七份文档各自讲了什么

| 文件 | 性质 | 一句话要点 |
|---|---|---|
| `innovation-and-backlog-summary-1205.md` | 独立成熟度评估 + 待开发总表 | 系统完整（★★★★☆）、创新点真实但收益为零（★★★☆☆）、评测是最软一环（★★☆☆☆）；给出 S1–S9 短板与 A–G 七条开发线、P0-1…P2-3 优先级 |
| `dev-codex-goal-remain-note-12052139.md` | 当时 Goal 的**剩余 5 项** | 旧测试反馈修题 / 独立题与针对性噪声 / 四子项逐题净增 / RSI 发布判断 / 文本多模态与工程收口 |
| `dev-upgrade-note-12052139.md` | 创新点边界复核 | 字段级归因（`provenance.py`）与判别性检索（`selector.py`）是真实现；但 2026 年已被 AuditEval/BPMA、MemTrace、MSCE 等占位，只能主张更窄的口子 |
| `explainer-innovation-points-1205.md` / `explainer-memory-mechanism-1205.md` | 面向人的讲解 | 字段级归因 = 「每个字都划线记账」；判别性检索 = 「找能分辨的证据而不是找相似的」 |
| `agent-memory-eval-datasets-catalog-1205.md` | 评测数据集清单 | 12-06/12-07 的纵向赛道（LongMemEval-S、LoCoMo、PersonaMem、MAB、BEAM、Mem-Gallery）即由此展开 |
| `overnight-goal-prompt-1205.md` | 夜间自主开发提示词 | 定义红线（不删改既有结果、不放宽门禁、不伪造数字、不 push）与 P0-A/P0-B/P0-C/P1-D/P2-E 任务 |

---

## 二、当前工程状态（2026-12-08 实测）

| 项 | 状态 |
|---|---|
| 测试 | `pytest tests -q --no-cov`：**2065 passed**（12-05 时为 905） |
| Lint | `ruff check src tests benchmarks`：**全过**（12-05 时 benchmarks 有 11 项） |
| 类型 | `mypy src`：**0 问题 / 234 个源文件** |
| 单文件 ≤300 行（AGENTS.md 硬规范） | `src/` 与 `benchmarks/` 已无超限文件；**仍有 4 个测试文件超限**：`tests/test_console_training.py` 446、`test_console_rsi.py` 369、`test_console_eval.py` 364、`test_console_audit.py` 309 |
| 最近提交 | `2330ab7 feat(benchmarks): 修复后隔离臂重测落盘，并把 replacement 长度上限边界做成可复现探针`（本地提交，未 push） |
| 工作树 | 12 个 tracked 文件被修改（`pyproject.toml`、`AGENTS.md`、`.gitignore`、`ci.yml`、`docs/{api-reference,architecture,evaluation-runbook,paper-mapping}.md`、`src/dmsa/{errors,error_codes}.py`、`benchmarks/coding/sequence_retry_trials.py`、`MANIFEST.in`）+ **402 个未跟踪条目**（纵向赛道结果、console、`.trae/` 等）。这些是外部未提交改动，本次未动 |
| 未复验 | 12-05 记录的「2 项测试对临时目录位置敏感」本轮**只在默认 tmp 下跑过**，未用 `--basetemp` 复验 |

---

## 三、历史 goal 目标完成度盘点

### 3.1 Codex Goal 剩余 5 项（`dev-codex-goal-remain-note-12052139.md`）

| # | 目标 | 状态 | 证据 |
|---|---|---|---|
| 1 | 证明旧测试反馈能帮助修题 | **未完成（机制可运行，跨题净增未证明）** | 三组对照在 toolz/cattrs 已研究题上均未修好（`public-preservation-retry.json`、`public-regression-retry.json`）；受限 AST 候选只在 toolz 一题通过 28/28 探针与独立目标测试 |
| 2 | 补齐独立题与针对性噪声 | **部分完成** | `oracle-labels-1205.json`：16 个 item、13 个同时有 `oracle_ids`+`control_ids`，但**字符口径等长只有 5 个**；同名异义 / 过时版本 / 相反条件三类干扰仍缺席；`independent-cohort.json` 仍是 12-04 的 8 配对，`oracle` 字段仍为 `missing_human_label` |
| 3 | 四子项逐题净增 | **未完成** | 无 12-05 之后的新结果；`independent-cohort.json` / `combined-cohort-gate.json` 仍是 12-04 |
| 4 | RSI 独立发布判断 | **未完成** | 门禁仍 `insufficient_support` / `rejected`，没有新的门禁结果文件 |
| 5 | 文本、多模态基线 + 工程收口 | **大部分完成** | 文本赛道已建成 6 个数据集 + LongMemEval-S 500 的可复现基线；ruff 已清零；**多模态仍只有** `visual-windows-ocr-fixed.json` 的两张图对照，事实更新/失效传播（F2）未做 |

### 3.2 夜间任务清单（`overnight-goal-prompt-1205.md`）

| 任务 | 状态 | 产出 |
|---|---|---|
| P0-A 判别器零产出诊断 | **完成** | `diagnostic-zero-output-1205.json`、`-1205-current-reader.json`、`-1206-relaxed.json`、`-1206-current.json`、`contrast-availability-1206.json` |
| P0-B 归因审计脚本 | **完成（仅自身）** | `benchmarks/coding/attribution_audit.py` + 10/13 个反例；竞品 4 家全部 `skipped`（`competitor-probe-1206.json`，无对比数字） |
| P0-C 修地板（只诊断） | **诊断完成 + 12-06 修了基础设施缺陷** | `floor-diagnosis-1205.json`；12-06 定位并修复 Ollama 结构化输出残缺载荷（`ollama-schema-predict-1206*.json`） |
| P1-D 独立样本与噪声 | **部分完成** | `oracle-labels-1205.json`（见上） |
| P2-E 工程收口 | **基本完成** | 3 个超 300 行源文件已拆、benchmarks ruff 清零、8 个超长测试文件已拆（`3f92b01`）；残留 4 个 console 测试文件超限、basetemp 敏感未复验 |

### 3.3 12-06 的 `/goal` 五项（全部完成）

1. 修 Ollama schema + 长输出残缺载荷 —— 完成（`generation_cache.py` 逐档收紧 `replacement` 长度回退）。
2. 主指标从 `pass` 换成失败模式分布 —— 完成（`benchmarks/coding/failure_modes.py`，`budget_ablation.py` 自带分布）。
3. `pass` 改多次生成 + 多数票 + 噪声底作区间 —— 完成（`benchmarks/coding/pass_vote.py`；实测结论是**重复生成无信息量**）。
4. 数据完整性 —— 完成（`result_integrity.py`：`public-frozen-fresh.json` 补 `first256` 8 行并加 `arm_aliases`；7 份诊断补 `model_digest` / `flush`）。
5. 判别器相反对样本统计 —— 完成（`contrast_availability.py`：相反对可用组数为 0，根因是语料而非门限）。

### 3.4 纵向赛道 6 个目标（`vertical-final-summary.json` → `objective_audit`）

| # | 目标 | 状态 |
|---|---|---|
| 1 | 会话日期 + 写入序号时间坐标 A/B | `completed_no_significant_substring_gain`（无显著收益） |
| 2 | 弃答门与弃答精确率/召回率 | `evaluated_zero_error_points_have_large_accuracy_cost`（**没有**同时保住 e2e 又把未命中错误降为 0 的可部署点） |
| 3 | 偏好题规则 → embedding → judge 三级判分 | `automated_levels_done_human_validation_pending`（**人工双标 0/30**） |
| 4 | 固定证据的 4B/8B/14B/32B 与无证据先验对照 | `completed_local_models`（仅本地模型，无外部端点） |
| 5 | CUDA TEI / Qwen3-Embedding hybrid 臂 | `completed` |
| 6 | 偏好槽位 + 极性 + 有效区间 + 置信度投影层 | `deferred_as_instructed_after_baselines`（**未开发**） |

---

## 四、最新评测结论

### 4.1 编码赛道（1205–1206，模型指纹 `cf3a8117…`）

**生成协议前提**：本地模型 2026-12-05 23:45 被重建（`c6eae078…` → `cf3a8117…`），历史单次运行数字带未知运行间方差；deep flush 下 3 个 prompt 各 3–4 次生成逐字一致，但**只有 1 个复现了历史回答**。因此新实验必须自建基线，不得与历史数字混用（`generation-determinism-1206*.json`）。

**基础设施缺陷（已修）**：Ollama 在 schema 约束 + 长输出下返回 `done=false` 且无 usage 的残缺载荷。触发条件与 seed / temperature / `num_ctx` / schema 形状无关，`num_predict` 320 正常、352 起失败；给 `replacement` 加 `maxLength` 时 600/610 可用、**620/700 中止**。修复方式是把 `replacement` 长度逐档收紧（600→400→200）回退。修复后 `ev768_out512` 臂：`incomplete_generation` 4→0、`first_complete` 4→8、`applicable` 0→4、**`passed` 仍为 0**、`schema_fallback` 4；48 个共有键中 44 个与修复前逐字相同。截断本身无法避免：每个可用上限下模型都把 `replacement` 顶到上限，补丁能编译但语义断言失败。

**主指标 = 失败模式分布**（`failure-modes-1206-frozen-fresh.json` / `-relaxed.json`）：

| 语料 | 臂 | 行数 | 首轮失败模式 |
|---|---|---|---|
| 冻结回放 132 行 | 主臂 fixed/named/observed | 28 | `malformed_json` 14（50%）、`python_syntax` 4、`outside_shown_lines` 4、`applied` 6 |
| 同上 | first384 / first512 | 8 | `malformed_json` **0** |
| 本轮 176 行 | base（证据 256 / 首轮 256） | 16 | `unknown_file_or_range` 8、`malformed_json` 4、`applied` 4 |
| 本轮 | out512 | 16 | `unknown_file_or_range` 12、`applied` 4 |
| 本轮 | ev768_out512 | 16 | `malformed_json` 8、`applied` 4、`python_syntax` 2 |

两份结果的 `other_prefixes` 都为空，即错误分类没有漏项。

**「首轮预算 256→512」这条收益的真实边界**（`budget-ablation-1206-fallback-paired.json`，16 个配对键）：`first_complete` 12→16（变化的 4 行全在 `marshmallow/5761bea`），`applicable` 4→4，`passed` 4→4，**`pass` 变化 0 行**。也就是说它买到的只是「首轮输出完整」，不是「多修好题」。

**`pass` 不可用**（`pass-vote-1206-*.json`）：噪声底 48 个配对键里翻转 8 次（16.7%），且集中在同一项目的 4 条通过行。repeat 模式 88 组 `split_groups=0`、`vote_informative=false`（两次 repeat 的提示指纹、回答哈希、`pass` 全部相同）；variant 模式 8 组里有 2 组 4:4 平票（`humanize/ca892b3` 两个噪声），`majority_passed=0`，区间半宽 0.258（n=8）/ 0.078（n=88）。

**判别器**（`contrast-availability-1206.json`）：三份诊断按 `trace_selector` 判定式独立重算，与记录逐项一致；`groups_contrast_available` 与 `n_accepted_pairs` 全为 0。历史快照 reader 下有 12 个双补丁组（全部在 more-itertools），但**没有任何一组出现两种判定**（`groups_two_states=0`）；当前 reader 把 check 粒度从类级改成方法级后，这些组被拆成单卡组。结论：零产出的原因是语料里不存在「同一 check 在两个补丁下判定相反」的样本，不是门限或算法；保持 `diagnostic_weight` 默认关闭是正确处置。

**字段级归因绑定率**（`attribution-audit-1206-*.json`，只主张字段级补丁↔测试绑定，与 BPMA/AuditEval 的记录级五类查询不同层级）：

| 口径 | 反例数 | 绑定正确率 | ground truth 覆盖率 |
|---|---|---|---|
| 严格（只认文件名） | 10 | 0.857 | 0.600 |
| 放宽（强绑定优先 + 唯一候选包范围回退） | 10 | 0.875 | 0.700 |
| 严格 | 13 | 0.857 | 0.545 |
| 放宽 | 13 | **0.778** | 0.636 |

错绑类型集中在 `unrelated_anonymous_pass`（+1 例 `no_ground_truth`）。放宽档的代价：28 题冻结语料上严格档 28/28 逐字复现历史 `visible_hash`，放宽档只有 18/28，token 总量 +2831 —— 任何以「证据逐字复现历史」为前提的历史数字在放宽档下都不再成立（`evidence-relaxation-impact-1206.json`）。竞品（mem0 / zep / letta / a-mem）**全部 skipped，无对比数字**。

### 4.2 纵向 / 文本赛道（1206–1207，LongMemEval-S 500 题为主）

**检索**（`vertical-final-summary.json`）：sparse `recall_any@5=0.706`、`recall_all@5=0.384`、`MRR=0.4523`；Qwen3-Embedding hybrid `recall_any@5=0.942–0.946`、`recall_all@5=0.686–0.702`、`MRR=0.7816–0.8078`。R@1/R@5/all5 的配对 McNemar p 均为 0。最弱题型是 `single-session-preference`（sparse 0.30 → hybrid 0.667–0.733）。

**问答（4B，substring 代理）**：

| 臂 | e2e | 备注 |
|---|---|---|
| no_memory | 0.070 | 无证据先验 120 题 e2e 0.0833（8B 0.025） |
| sparse_evidence | 0.212–0.216 | 147 个 gold-miss 全部仍作答，`wrong_answer_rate_on_miss` 代理 0.9388 |
| sparse_evidence_gated | 0.174 | 弃答 32.4%，`safe_outcome_rate` 0.216→0.374 |
| hybrid（Qwen3-Embedding） | 0.280–0.286 | vs sparse 配对 500 题 McNemar p=0.000628 / 0.000187 |

**记忆确有贡献**：`no_memory − sparse_evidence` 配对 500 题，sparse-only 成功 87、arm-only 16、p=0.0，F1 Δ=−0.105（95% CI [−0.1312, −0.0803]）。

**时间坐标（会话日期 / 写入序号）无显著收益**：日期单臂 p=0.349、序号 p=0.620、日期+序号 p=1.0；时序推理与知识更新两个焦点题型的 6 个比较 BH-FDR q 全为 1.0。

**弃答门没有可部署点**：sparse 要让 147 个 miss 全部不再作答必须弃答 500/500（e2e→0）；Qwen hybrid 需弃答 429/500（e2e 0.286→0.056）。500 题 strict-embedded 提示把未命中作答降到 18/147（abstain 0.652、e2e 0.138），但误弃 197 个 hit。这些都是**使用正确性标签的事后诊断**，不是可部署阈值；未命中标签是 gold-session 代理，**不是人工编造率**。

**模型尺寸**：500 题 user-only 下 32B vs 4B 的 substring p=0.133674，但 F1 Δ=0.1018（CI [0.0734, 0.1332]）——同时 4B 有 482/500 触及 128-token 上限而 32B 为 0/500，F1 差异受截断与抽取混淆。首行停止的四尺寸 e2e 为 0.270 / 0.244 / 0.264 / 0.300（未做多重比较校正）。`dmsa-eval-qwen3:4b` 的 prompt-only 模板会丢弃 system role，其旧默认/强制/先验结果**不能**解释为指令遵循对照。

**judge 未采信**：`preference-human-v1` 口径已确认，但双标进度 left=0/30、right=0/30，`verified=false`、`calibrated=false`，judge 不进主指标。

**跨数据集 100 题**（4B，`top_k=5`、`max_chars=1200`，`judge_verified=false`）：

| 数据集 | no_memory e2e | sparse e2e | 证据召回 | 备注 |
|---|---|---|---|---|
| LoCoMo | 0.03 | 0.07 | 0.57 | recency 臂 0.05 |
| LoCoMo-zh | 0.00 | 0.07 | 0.78 | recency 臂 0.06 |
| PersonaMem | 0.01（MCQ 0.39） | 0.01（**MCQ 0.49**） | n/a | recency MCQ 0.40 |
| MAB Conflict Resolution | 0.11 | 0.17 | n/a | recency 0.14 |
| BEAM 100K | 0.00 | 0.01 | 0.862 | 87 题有召回标签 |
| Mem-Gallery | 0.04 | 0.09 | 0.80 | recency 0.07 |

共同现象：**检索召回已经很高（0.57–0.86），但 substring e2e 只有 0.01–0.17**；`recency_evidence` 臂在 5/6 个数据集上不如 sparse。

### 4.3 两条赛道的共同方法论结论

1. 代理指标与官方成绩必须分开：所有 `official_score` 为 `null`，judge 未验证，substring 错误率不是人工事实性审计。
2. 记忆在文本赛道有可测的正收益（+14.2pp e2e vs 无记忆），在编码赛道**仍无整题净增**。
3. 编码赛道的瓶颈在**解题器与输出协议**，不在检索：首轮 JSON 畸形 50%、可应用 6/28、通过 0；证据预算加到 768 反而把首轮完整率打回 8/16。
4. 判别器与四臂区分力实验在当前语料上**无法产出**，缺的是「同一 check 在两个补丁下判定相反」的样本。

---

## 五、明确还没开发的（按目标归类）

**编码赛道**

1. 四子项（Relevant/Noisy × Bug/Feature）逐题净增统计 —— 完成（`slice_net_gain` 配对报表，见「第 1 项」条目）。
2. 区分力消融四臂（臂3 能区分 vs 臂4 同源等长不能区分）—— 判别侧预检完成（臂3 89/89 对 `notes>0`、臂4 0/228，见「续八」）；solver 侧整题净增（模型评测）未做。
3. 独立确认集冻结与扩样（每子项 ≥16 配对、跨 ≥4 仓）—— 语料侧完成（冻结计划固定禁改、仓间零重叠；2026-12-08 扩样六批 b1–b6 后按 `(repo, revision)` 去重并上旧计划共 67 配对、9 仓，子项 16/18/17/16 全部 ≥16，见续十九）；解题器侧「首档回退上限 600→610」（决定②）与 14B 模型档（续二七）前置已落实，但执行被外部状态硬阻塞：冻结计划模型 digest `768323a7…` 与当前 Ollama 任何模型都失配、9 仓中 6 个扩样仓检出已不在盘上，重跑需重新冻结计划（协议变更，待拍板）或恢复旧模型与仓检出，详见续三一。
4. 同名异义 / 过时版本 / 相反条件三类针对性噪声 —— 检索侧完成（合成语料误导记忆率与最差噪声切片，见「续十一」；真实仓挖矿语料与实测见「续十七」：同名异义 4 对误导率 0.25、过时版本 4 对 0.0、相反条件 1 对两侧均未进 top-5）；解题器侧任务损失未做。
5. 人工最佳历史证据接入评测（已有 13 例标注但字符等长只有 5 例）—— 接入完成（`oracle_gate.py` 准入 + `oracle_cohort_join.py` 折进两份 cohort 报告：13 行 `human_labelled` / 5 行等长可入，与门禁绑定逐项一致，见「续十四」）；第四臂等长对照的 solver 侧评测执行、候选池补齐仍未做。
6. RSI 独立发布判断与冻结策略验证 —— 未做（门禁仍 `insufficient_support`）。
7. 旧测试反馈在更多题上的验证 + 「何时不该用旧测试反馈」的判据整理 —— 判据半完成（7 条否决判据已落 docs，见「第 7 项」条目）；更多题验证未做。
8. 跨系统归因审计（mem0 / zep / letta / a-mem）—— 依赖缺失，全部 skipped。
9. 判别证据来源扩展（参数化用例、断言展开、退出码、`0 failed` 归一化同步到判别侧）—— 完成（`line_verdict` 共享判定归一，见「第 9 项」条目）。
10. 语料侧：构造/采集「同一 check 在两个补丁下判定相反」的样本 —— 批量采集 + 测量完成（真实 revert/二次修复链 17 条、对照组 16，见「续六」）；solver 侧整题净增未做。

**写入与可信度（`innovation-and-backlog-summary-1205.md` E 线）**

11. 信任从「记录」升级为「状态」并进入冲突处理/合并/淘汰/装包（`trust_weight` 仍 0.02）—— 完成（确定性实现 + 合成语料配对回放，见「续十」）。
12. 观测/事实层的同键撤销与 re-promote —— 完成（事实层 + 观测层，见「续」「续二」「续三」条目）。
13. 写入门控的拒绝分布报表 —— 完成（`dmsa.write.admission.<reason>` 计数 + `write_gate_report`，见「第 13 项」条目）。
14. 临时噪音拦截、跨语言/跨表述去重 —— 完成（`coding/noise.py` 确定性零依赖实现，见「第 14 项」条目）。
15. 时序单位口径统一（毫秒 vs 秒）—— 完成（边界统一 Unix 秒并校验，见「第 15 项」条目）。

**检索与架构（`docs/OPEN_ISSUES.md`）**

16. 缺陷根因因果链（测试失败 → 栈帧 → 修改点 → 引入版本），对准 Bug 51.52% vs Feature 70.59% 的 19pp 落差 —— 抽取半完成（`kernel/root_cause.py` + `[root-cause]` 装包，见「第 16 项」条目）；19pp 落差未重测。
17. 代码结构理解从 5 类正则锚点升级到 AST 默认路径 —— 完成（`code_structure.py` AST 结构关系默认写入，见「续七」）；检索质量影响已实测（「续二十一」/「续二十二」）：初版真实语料 0 条 AST 边（对话式切片不解析），补围栏块 + diff 片段 def 切块解析后 212 条边可删，消融边际影响仍为 0（134 例金标 top-5 召回 / NDCG 不变）——机制可判别、数据面完整，不声称检索提升。
18. `relation_window` / `lineage_window` / `verification_weight` / `observation_weight` / `slot_packing` / `history_chain` / `applicability` 七个开关的实测默认值 —— 完成（合成语料配对回放见「续九」；真实历史语料 134 例配对回放见「续二十」：仅 `relation_window` 微增 +0.47pp 召回 / 噪声组 +0.93pp 且门禁 v3 未过，其余 6 开关零净增——定值结论默认保持 `0`、逐处「需手动开启」）。
19. 门禁维度扩展（纳入取代信息送达率 / provenance 正确性），让 lineage 与透明度改动可自动晋升 —— 完成（`offline-rsi-gate-v3`，见「续五」）。
20. `[episode]` 卡接成 PMD DAG 节点 —— 完成（`dag_view` 确定性零依赖实现，见「续八」）。
21. 条件化冲突分支（离线）—— 完成（确定性半边见「续八」；隐式条件语义抽取的模型半边见「续三十」：注入式文本模型抽取 + 显式优先融合 + `rekey_conditions` 离线重算，写入路径零依赖不变）。
22. 稠密通道 ANN vs SQLite 精确扫描同题对照、1.8B token 规模压测 —— 三档曲线已落盘（本地模式 `ann-vs-exact-1208.json` 10k/100k + 服务端 `ann-vs-exact-server-1208.json` 10k/100k/1M，见「续十六」「续二十三」）：10k/100k 双臂 R@5 0.975、ANN P95 显著更低；1M 档入库 2570.3s、ANN P95 43.8ms 但 R@5=0.0（探针实证为近重复噪声簇下 HNSW 图可达性失效，同过滤 exact=True 金标 R@5=1.0，非数据缺失），1.8B token 规模未做。

**文本 / 多模态赛道**

23. 纵向目标 6：偏好槽位 + 极性 + 有效区间 + 置信度投影层 —— 明确 deferred。
24. 偏好 judge 的人工双标（30 例 × 2 名标注者）—— 0/30。
25. 事实更新与失效传播（F2）、指定日期 as-of 准确率与失效事实误返率 —— 完成（事实层 + 支持边传播 + 观测层确定性测量，as_of_accuracy 1.0、误返率 0.0，见「续」「续二」「续三」条目）。
26. 多模态三档对照（OCR 文本 / 局部裁剪 / 原图回读）扩展到两张图以上、OCR 置信度降级标注 —— 完成（8 张合成夹具 + 真 WinRT OCR 实测，见「续十三」）；真实截图语料未做。

**工程**

27. 4 个 console 测试文件超 300 行需拆分。—— 完成（全仓 `.py` 超限文件数 0，见「续四」条目）。
28. `--basetemp` 位置敏感的 2 项测试未复验、未修。—— 完成（两种 tmp 位置全量通过，见「续四」条目）。
29. 交付损耗四层报表（候选 → 入选 → 实际返回 → Answer 可见前缀）—— 完成（`delivery_loss.py` 四层报表 + `miss_attribution.py` 归因已落盘，见「评测基建」条目）。
30. 「触发但零产出」常驻计数器进回归门禁 —— 完成（`dmsa_selector_diagnostic_*` 计数器 + 回归测试，见「常驻计数器」条目）。

---

## 六、未来可优化方向（按「收益 ÷ 成本」排序）

### P0 · 先把测量工具修到有分辨率

| 动作 | 为什么 | 验证指标 |
|---|---|---|
| 把编码赛道的解题器换成能通过基线题的配置（提高首轮输出预算到 768+ 并同时放宽 `replacement` 上限到实测可用的 610，或换 8B/14B 评测模型），**在冻结子集上先证明 `baseline_pass` 显著 > 0** | 现在 `passed` 为 0 或集中在同一题，一切记忆收益不可测；1206 已证明 256→512 只买来「首轮完整」 | `baseline_pass` 占比；失败模式分布中 `applied` 比例；`malformed_json` 首轮率。**2026-12-12 实测收口（续二十五/二十六/二十七）：8B/14B/32B × 预算 256→1024 全部跑毕，`baseline_pass` 均 0/8；预算与模型规模只重塑失败形态（截断→语法不合法/测试不过），瓶颈在编辑正确性；下一步需输出协议/编辑表示改造，另行立项** |
| 为编码赛道补「同一 check 在两个补丁下判定相反」的语料（可从公开仓的真实 revert / 二次修复提交里筛） | 判别器与四臂消融的唯一前提；现在 `groups_two_states=0` | `groups_contrast_available`；`notes>0` 次数 / `triggered` 次数 |
| 冻结开发集与独立确认集，并把 13 例 oracle 标注（补齐字符等长）接进 `independent-cohort` | 8/12 配对永远 `insufficient_support` | 每子项 ≥16 配对、跨 ≥4 仓、确认集零重叠 |

### P1 · 把已有正收益做实

| 动作 | 为什么 | 验证指标 |
|---|---|---|
| 纵向赛道：把 hybrid 检索（+24pp R@5、+6–7pp e2e）固化为默认检索配置，并单独报告 `single-session-preference` 的短板 | 这是目前**唯一**站得住的、跨 500 题显著的记忆收益 | 配对 McNemar p；分题型 R@5 与 e2e |
| 纵向赛道：把「检索召回高但 e2e 低」拆成四层报表（候选 / 入选 / 实际返回 / Answer 可见前缀），并对 147 个 miss 做「证据已在上下文但答错」的归因 | 召回 0.706–0.946 而 e2e 仅 0.21–0.29，瓶颈在交付与作答而非召回 | 四层 recall；hit/miss 条件准确率；`substantive_answer_on_miss` |
| 编码赛道：把主指标固定为失败模式分布 + 预算配对表，`pass` 只作附属字段并附噪声底区间 | `pass` 在 48 键里翻转 8 次，重复生成无信息量 | `failure_modes` 分布；`vote_informative`；区间半宽 |
| 归因审计：先补齐竞品依赖再跑跨系统对照；否则明确只主张自身字段级绑定率 | 论文级主张需要「这是通病还是 DMSA 的 bug」的答案 | 各系统绑定正确率与错绑类型分布 |
| 门控拒绝分布 + 信任入环（`trust_weight` 从 0.02 起步做配对回放） | 门控是一次性的，无法治理「已误接收且继续活跃」的记忆 | 各 `reason` 拒绝率；信任调整导致的换位率 |

### P2 · 能力与文档对齐、规模与工程

| 动作 | 为什么 | 验证指标 |
|---|---|---|
| 七个默认 0 的开关：逐个用配对回放定值，无支撑的在文档每处标注「需手动开启」 | 现在文档当卖点写、默认跑不出来 | 每开关的配对净增与预算合规（token ±5%） |
| 缺陷根因因果链 + AST 锚点默认化 | 对准最大的 19pp 落差 | Bug vs Feature 的 e2e 差 |
| 门禁维度扩展（取代信息送达率 / provenance 正确性） | 否则透明度能力永远只能手动开 | 新维度下的晋升/拒绝记录 |
| 稠密 ANN 与精确扫描同题对照、10k/100k/1M 切片 P95 曲线 | 决定能否走出单机/小团队 | 三条 P95 曲线 |
| 拆分 4 个超 300 行 console 测试文件；复验并修 `--basetemp` 敏感测试 | AGENTS.md 硬规范 + 可复现性 | 超限文件数 0；两种 tmp 位置下测试全过 |
| 多模态三档对照扩样 + OCR 置信度降级标注；事实更新与失效传播 | 多模态目前只有两张图 | 字段正确率分档；失效事实误返率 |

### 需要你决定的（不应由我自行启动）

1. 历史 strict 实验里 `ev512_out512_window` 的 4 行残缺载荷是否按某个证据口径重跑。
2. 收紧档第一档是否从 600 提到实测上限 610（会让已缓存的 4 个回答失效）。
3. 是否加「主路径已知失败」标记文件，省掉每次重跑必然失败的 3 次原样请求。
4. 外部未提交改动（12 个 tracked 修改 + 402 个未跟踪条目，含 4 个超 300 行测试文件）是否提交。

---

## 七、证据文件索引

**编码赛道**：`benchmarks/results/` 下 `generation-determinism-1206*.json`、`ollama-schema-predict-1206*.json`、`budget-ablation-1206-*.json`、`failure-modes-1206-*.json`、`pass-vote-1206-*.json`、`contrast-availability-1206.json`、`attribution-audit-1205/1206-*.json`、`evidence-relaxation-impact-1206.json`、`oracle-labels-1205.json`、`competitor-probe-1206.json`、`floor-diagnosis-1205.json`、`integrity-audit-1206-*.json`、`public-frozen-fresh.json`（已补 `first256` 与 `arm_aliases`）。

**纵向赛道**：`vertical-final-summary.json`（总表）、`vertical-gate-frontier-*.json`、`vertical-gate-combination-*.json`、`vertical-judge-evaluation-v4-blind.json`、`vertical-preference-embedding-calibration-v4-blind.json`、`vertical-{locomo,locomo-zh,personamem,mab-conflict,beam100k,memgallery}-qa-100-1207.json`。

**文档**：`docs/paper-mapping.md`（12-07 已补 Ollama 模板溯源、弃答门前沿、组合门、时间坐标多重比较校正、judge 覆盖门禁、归因绑定强度与代价）、`docs/evaluation-runbook.md`、`docs/algorithms/coding-memory.md`、`docs/OPEN_ISSUES.md`、`docs/note/` 七份 12-05 文档。

## 八、复现命令

```powershell
# 三项检查
& .venv\Scripts\python.exe -m pytest tests -q --no-cov
& .venv\Scripts\python.exe -m ruff check src tests benchmarks --output-format concise
& .venv\Scripts\python.exe -m mypy src

# 编码赛道（需要 $env:DMSA_BENCH_MODEL='dmsa-eval-qwen3:4b' 与本地 Ollama）
& .venv\Scripts\python.exe -m benchmarks.coding.failure_modes --result benchmarks/results/public-frozen-fresh.json --output benchmarks/results/failure-modes-1206-frozen-fresh.json
& .venv\Scripts\python.exe -m benchmarks.coding.pass_vote --experiment <exp> --mode repeat --noise-floor <floor.json> --output <out.json>
& .venv\Scripts\python.exe -m benchmarks.coding.contrast_availability --output benchmarks/results/contrast-availability-1206.json
& .venv\Scripts\python.exe -m benchmarks.coding.result_integrity --report <result.json>
```

> 说明：本文所有数字都能回到上述文件；凡是文件中标注 `unverified` / `pending_human_dual_labels` / `NOT_DEPLOYABLE` / `skipped` 的内容，本文按原样保留，没有升级为结论。

## 九、执行进展（2026-12-08 本轮）

本轮按上文优先级推进，红线不变：不删改既有结果、不放宽门禁、不伪造数字、不 push、不 commit（外部未提交改动待用户决定）。所有 `official_score` 保持 `null`。门禁现状：`pytest tests -q --no-cov` **2113 passed**、`ruff check src tests benchmarks` 干净、`mypy src` 干净。

**编码赛道**
- 第 1 项（四子项逐题净增）**完成**：`benchmarks/coding/slice_net_gain.py` + `slice_net_gain_pairing.py`，报表 `benchmarks/results/slice-net-gain-1208.json`（两臂配对差=同题/同噪声/同重复，主指标 pass）。实测（base→ev512，两 run 逐题一致）：bug/relevant 净增 **−2**、bug/noisy **−2**（同为 humanize/ca892b3 变坏）、feature 两个子项 **0**。噪声底对照 base→base_nl_strip/extra 在同样 4 键翻出相同 −2，**bug 子项负净增不能归因于证据预算**。每子项仅 2 题×2 重复，不做显著性。测试 `tests/test_coding_slice_net_gain.py` 9 项；报表与从三份消融回执重新生成的输出逐字节一致（可复现性核验通过）。
- 第 5 项（oracle 接进门禁）**部分完成**：`benchmarks/coding/oracle_gate.py` 已把 13 例标注折成机器可判定的准入（字符等长 ≤5% 才算等长对照），报表 `benchmarks/results/oracle-gate-1208.json`；第四臂（等长对照）评测执行仍未做。

**写入与可信度**
- 第 13 项（写入门控拒绝分布报表）**完成**：`dmsa.memory.coding.admission.observe` 落常驻计数器 `dmsa.write.admission.<reason>`，`benchmarks/coding/write_gate_report.py` 出分布报表（未知 reason 单列、空分母比率 null）；冻结语料回放 `benchmarks/results/write-gate-distribution-1208.json`（26 判定全 novel，拒绝路径由单元测试覆盖）。
- 第 12 项（同键撤销与 re-promote）**完成（事实层）**：`adapters/fact_supersede.py` 把同键有效性替换扩展到 `temporal_facts`——同键（subject+relation）无界新状态撤销冲突旧状态（有界时间窗不参与，保住「临时区间结束恢复长期事实」语义），原文保留、`fact_history` 审计、`revoke`/`repromote` 是显式撤销与 re-promote 通道；撤销决定带 revision 不回溯，同 revision 并列矛盾保留出处，双向判定使乱序回填终态一致。测试 `tests/test_fact_supersede.py` 8 项 + 既有 `test_track_views.py` 8 项语义未破坏。观测层（`kernel/observations.py`）的完整生命周期仍待做。对文本赛道成绩的影响未重测，不声称提升。
- 第 15 项（时序单位口径统一）**完成**：`SourceMessage.timestamp` / `AsOf.timestamp` 边界统一为 Unix 秒（`MAX_UNIX_SECONDS = 32503680000`，公元 3000；毫秒量级误传直接抛 `CodingMemoryValidationError`，不再被写成公元 5 万年的 `created_at`）；`latency_ms` 等保持毫秒口径，按字段名后缀区分，不做自动换算。测试 `tests/test_timestamp_unit_guard.py`，口径写进 `docs/api-reference.md`。

**检索与架构**
- 第 18 项（七开关实测默认值）**文档半完成**：七个 SearchPolicy 开关默认 0 的事实在 api-reference / OPEN_ISSUES / paper-mapping 等 9 处文档核对完毕；实测评估仍待跑。
- 判别器「触发但零产出」常驻计数器（P2）**完成**：`dmsa_selector_diagnostic_{triggered,zero_output,notes}_total` + `tests/test_diagnostic_zero_output_counter.py`。

**评测基建（P1/P2）**：四层交付损耗 `benchmarks/vertical/delivery_loss.py`（sparse 0.706/0.294/0.216 vs hybrid 0.946/0.388/0.270）+ 归因 `miss_attribution.py`（sparse 147 miss 中 134「无证据仍作答」、9「证据在场答错」）+ 结构化输出残缺载荷按 replacement 长度收紧回退，结果均已落盘并写入 `docs/evaluation-runbook.md` / `docs/paper-mapping.md`。

**未做（保持「未做」不升格）**：第 2、3、4、6、7（验证半）、8、10、11、16（召回影响未重测）、17（结构理解剩余）、19、20、21、22 项及文本/多模态剩余与工程各线；均需模型重跑、人工双标注、语料采集或大范围架构改动，本轮不冒进。**待用户决策的 4 项**（重测 ev512_out512_window 的 4 行残缺载荷、首级回退上限 600→610、known-failure 标记文件、外部未提交改动是否提交）仍未动。

**续（2026-12-08 晚些时候）**

- 第 9 项（判别证据来源扩展）**完成**：判定归一收敛为共享函数 `dmsa.memory.coding.extraction.line_verdict`，验证侧（`adapters/verification.py`）、失败前观测标注（`coding/episodes.py`）、判别侧（`kernel/selector.py`）、适用性过滤与历史链共用同一口径——`0 failed`/`0 errors` 剔除、`0 passed` 不算通过、混合信号按失败计，新增退出码行（`exit code N`）与断言展开行（`actual=…`）两类判定来源，参数化 nodeid 的引号/括号收尾纳入锚定（`CHECK` lookahead 放宽）。测试 `tests/test_selector_verdict_sources.py` 4 项 + 既有判别器测试无回归；口径写入 `docs/algorithms/diagnostic-evidence.md` 与 `docs/paper-mapping.md`。**对判别产出的影响未重测**（`groups_two_states=0` 的语料结论不因此改变）。
- 第 27/28 项（工程收口）**完成**：全仓 `.py` 超 300 行文件数为 0（最大 300 行整，console 测试最大 294）；`--basetemp=.pytest_tmp_run`（工作区内）与默认临时目录两种位置下全量 **2117 passed**，12-05 记录的两个位置敏感用例（`test_coding_selftest.py::test_http_selftest_solves_from_retrieved_evidence`、`test_portable_contracts.py::test_real_pytest_failure_is_distinct_from_a_source_expectation`）在当前树两种位置下均通过。
- 第 25 项（F2）**测量半完成**：新增确定性测量 `benchmarks/vertical/fact_freshness.py`（6 个带真值场景 × 10 查询，写入走 `CodingMemory.add` 全路径、查询走 `EvidenceViews` 事实通道，不调用模型），指标为指定日期 as-of 准确率与失效事实误返率；实测 `as_of_accuracy` 1.0（10/10）、`stale_fact_misreturn_rate` 0.0（0/7），结果落盘 `benchmarks/results/fact-freshness-1208.json`（`official_score: null`，夹具是构造的最小语义对照，非外部数据集）。F2 的观测层失效传播（支持边 → stale/重算/uncertain）仍未做。测试 `tests/test_fact_freshness_bench.py` 3 项。
- 第 14 项（临时噪音拦截 + 跨语言/跨表述去重）**完成（确定性零依赖实现）**：新增 `src/dmsa/memory/coding/noise.py`——E4 `is_transient_noise` 按「命令/调试输出信号 + 无路径/符号/测试引用/围栏/文件名锚点 + 信息密度」判定（短句 ≤60 字符还须带瞬态标记「刚才/ping/now…」，长文本须 ≥60% 非空行是调试行；协议版本串 `HTTP/1.1` 不算路径锚点），全噪音请求按新原因 `transient_noise` 拒绝；E5 `cross_script_duplicate` 在词集 Jaccard 之外补判跨表述重复（一边中文为主另一边 ASCII 为主 + 数字/路径字面量签名一致 + 归一化硬锚点子集 ≥2 对齐），同语言换述留给可选语义视图。`admission.py` 已接线（REASONS 由 5 种增至 6 种），写入侧 salvage 规则不受影响。测试 `tests/test_noise_guard.py` 6 项（噪音正反例/锚点豁免/跨语言边界/端到端拒绝/跨作者冲突/数字字面量否决）；全量 `pytest tests -q --no-cov` **2126 passed**、ruff/mypy 干净。口径写入 `docs/api-reference.md`、`docs/algorithms/coding-memory-extensions.md`、`docs/algorithms/coding-memory.md`、`docs/paper-mapping.md`。**门控抑制比例对下游检索质量的影响未重测**，不声称提升。
- 第 25 项（F2）**支持边失效传播完成**：新增 `src/dmsa/memory/adapters/fact_support.py`——派生事实支持边（`strong`/`weak`）显式登记（`record_support`），前提撤销/恢复沿边确定性传播：仍有落地支持（回溯到无派生活跃前提，成环不算）→ `recomputed` 照常返回，强依赖且无落地支持 → `stale` 查询剔除（`active_filter` 连同 `revoked` 排除），仅弱依赖 → `uncertain` 保留不升级；显式 `revoked` 不被传播覆盖，`recompute` 是恢复通道，多级级联收敛。`reconcile_on_insert`/`revoke`/`repromote` 自动触发传播。确定性测量 `benchmarks/vertical/fact_support_lifecycle.py`（4 场景 × 5 查询，不调用模型）实测 `as_of_accuracy` 1.0（4/4）、`stale_fact_misreturn_rate` 0.0（0/1），结果落盘 `benchmarks/results/fact-support-lifecycle-1208.json`（`official_score: null`；既有 `fact-freshness-1208.json` 不动）。测试 `tests/test_fact_support.py` 7 项 + `tests/test_fact_support_lifecycle_bench.py` 3 项；口径写入 `docs/api-reference.md`、`docs/algorithms/coding-memory-extensions.md`、`docs/paper-mapping.md`。第 12 项的观测层（`kernel/observations.py`）完整生命周期仍未做；对文本赛道成绩的影响未重测，不声称提升。

**续二（2026-12-08 晚些时候）**

- 第 17 项（代码结构理解升级 AST）**部分完成**：`defines` 锚点抽取升级为 AST 默认路径（`code_anchors.py` `_ast_qualified_symbols`，`ast.parse` 代码视图），注释/字符串假定义不再计入、限定链含外层函数（正则兜底只把类算上级）；解析失败回退正则，锚点种类仍 5 类。调用图、数据流、跨文件依赖推断**仍未做**。测试 `tests/test_code_anchors_ast.py` 3 项；全量 `pytest tests -q --no-cov` **2139 passed**、ruff/mypy 干净。口径写入 `docs/algorithms/coding-memory.md`、`docs/paper-mapping.md`。**检索质量影响未重测**，不声称提升。
- 第 7 项（旧测试反馈）**判据半完成**：把 12-07/12-08 负结果回放（cattrs 三组提示重试、public preservation/sequence/regression 重试、cattrs-old-tests）整理成「何时不该用旧测试反馈」7 条否决判据，落 `docs/algorithms/diagnostic-evidence.md`（失败 check 无交集、历史 patch 原样套用、旧测试通过当成功代理、回执缺失、异常文本无定位、输出预算触顶、无区分力不下结论）。「在更多题上的验证」需模型重跑，仍未做。
**续三（2026-12-08 晚些时候）**

- 第 12 项（同键撤销与 re-promote）**观测层完成**：`kernel/observation_lifecycle.py` 把同键有效性替换扩展到条件观测——键=`(session, metric, 条件集合)`、冲突=判定相反，入库双向归位（乱序回填终态一致）、同 revision 并列矛盾保留出处；`observation_status` 状态行 + `observation_history` 审计 + 显式 `revoke_observation`/`repromote_observation`；`condition_notes` 条件配对按查询口径（revision/timestamp）过滤已撤销观测，时间旅行不回溯；言语撤回仍由查询期 `_correct` 处理。测试 `tests/test_observation_lifecycle.py` 6 项 + 既有观测语义测试无回归；全量 `pytest tests -q --no-cov` **2145 passed**、ruff/mypy 干净、全部 `.py` ≤300 行。口径写入 `docs/api-reference.md`、`docs/algorithms/coding-memory-extensions.md`、`docs/paper-mapping.md`。**对检索质量与成绩的影响未重测**，不声称提升。
- 第 12/25 项（观测层）**确定性测量完成**：`benchmarks/vertical/observation_lifecycle.py`（4 场景 × 7 查询：同键撤销隐藏失效判定 / 同 revision 并列无配对 / 显式 revoke-repromote / 时间旅行不回溯，写入走 `CodingMemory.add` 全路径、查询走 `condition_notes` 观测通道，不调用模型）实测 `as_of_accuracy` 1.0（3/3）、`stale_observation_misreturn_rate` 0.0（0/4），结果落盘 `benchmarks/results/observation-lifecycle-1208.json`（`official_score: null`；既有两份 1208 结果文件不动）。测试 `tests/test_observation_lifecycle_bench.py` 3 项；全量 `pytest tests -q --no-cov` **2148 passed**、ruff/mypy 干净。
- 第 16 项（缺陷根因因果链）**抽取半完成**：`kernel/root_cause.py` 从轨迹原文确定性抽取「测试失败 → 栈帧 → 修改点 → 引入版本」因果链，`history_chain=2` 装包附 `[root-cause]` 笔记（`failure` 唯一 FAILED 节点 / `frames` 回溯最深帧 / `change` 只复制 history-chain 的 `entry` / `introduced` 只认显式引入表述；缺证据 `missing`，无失败节点不产出，不跨段猜链接）。测试 `tests/test_root_cause_chain.py` 5 项；全量 `pytest tests -q --no-cov` **2153 passed**、ruff/mypy 干净。口径写入 `docs/api-reference.md`、`docs/paper-mapping.md`。**对 Bug/Feature 召回落差的影响未重测**（需 AML 重跑），不声称提升。

**续四（2026-12-08）**

- 第 10 项（判别器对照语料）**语料半完成**：`benchmarks/coding/contrast_corpus.py` 从 `historical-tests` 回执缓存筛「同一 check 在同一相位、多个真实补丁下判定相反」的对照组——判定行原文与 git 提交身份为公开仓真实历史（packaging `tests/test_pylock.py::test_dist_filename` 的 fix #1117 → **真实 revert** #1122 → **二次修复** #1128 三补丁、platformdirs `tests/test_unix.py::test_user_dirs_read_like_xdg_user_dir` 两补丁），消息顺序与补丁围栏按真实相位拼装（补丁正文取真实提交 diff，`patch_provenance=commit-diff`），走完整 `mem.add` 写路径后 `trace_selector` 逐门复现 + `contrast_availability.measure` 独立重算（recount 与记录逐项一致）。实测 `benchmarks/results/contrast-corpus-1208.json`（`official_score: null`）：`groups_contrast_available` **2**（此前冻结语料为 0）、`triggered` 2、`notes_total` 5、`zero_output` 0、`notes_gt_zero_cases` 2，`first_failed_gate=none`——零产出确为语料侧缺口，验证指标现在可判别。同提交内翻转 124 个 check 仅作统计（不同相位，不计入对照组）。测试 `tests/test_contrast_corpus_bench.py` 4 项（含空组抛 `DMSAError`）；全量 `pytest tests -q --no-cov` **2157 passed**、ruff/mypy 干净。口径写入 `docs/paper-mapping.md`、`docs/evaluation-runbook.md`。**「真实 revert / 二次修复」批量采集与四臂消融仍未做**（第 5 项第四臂、区分力消融仍待跑）；对照组个位数，只证明指标可判别，不估计真实分布。
- `benchmarks/coding/diagnostic_trace.py` **修复潜在崩溃**：`trace_selector` 仍引用已删除的 `selector.VERDICT`（未提交的 line_verdict 重构遗留），首次扫描证据行即 `AttributeError`；逐门复现改用共享 `line_verdict`（`len(checks) == 1 and state`，与 `selector._discriminate` 同口径）。现有测试未覆盖该路径故未暴露；本次由对照语料基准的端到端用例覆盖。

**续五（2026-12-08）**

- 第 19 项（门禁维度扩展）**完成**：`offline-rsi-gate-v2` → `offline-rsi-gate-v3`。`CaseResult` 增加两个可选逐例透明度维度 `supersession_delivery`（取代信息送达率）与 `provenance_accuracy`（provenance 正确性），由 `run_replay` 新增的可选 `transparency_scorer` 逐例测量（`None` = 未测量；`dmsa.gradient.TransparencyScorer` 已导出）。`result_dict` 对未测量维度不落键，历史报告的序列化与指纹不变。门禁新增规则：测量维度在全报告「全测或全不测」（防挑样本混入晋升理由）、逐例不得回退、严格改善与 recall/NDCG 一样满足晋升条件，并豁免「没有收益的样本不允许变贵」的成本规则——标记文本本身有 token 成本，即 OPEN_ISSUES #7 要求的重标定。未测量报告的裁决与 v2 逐条相同；`gate_version` 仍严格相等校验，规则集长大后历史证据需重放才能注册。实测 `benchmarks/results/lineage-replay-gate-v3-1208.json`（`official_score: null`）：`lineage_window=1` 以送达率 0.00→1.00 严格改善、provenance 1.00 平、recall/NDCG 1.00 平，`gate_passed: true`（**晋升记录**）；同语料不带 scorer 的未测量报告按 v2 规则拒绝（**拒绝记录**，测试内断言）。
- `benchmarks/coding/lineage_replay.py` **语料修复 + 真相表评分**：旧两轮合成消息在现行写入管线下产生不了取代关系（`verdicts()` 的同消息绑定约束使「复核: …失效」散文行无法关闭旧卡，`_build_cases` 全部跳过，直接运行现返回 `{"error": "no valid replay case could be constructed"}`，`benchmarks/results/lineage-replay.json` 的 `cases: 2` 已不可复现——按红线保留不动）。语料改为符合 kernel 取代语义的三事件序列（早期补丁通过 → 同补丁失败验证触发 `outcome='superseded'` 并关闭旧版本 → 最终修复通过生成新卡并挂 `SUPERSEDED_BY` 边），透明度评分由 scorer 按命中真相表逐例计算（送达 = 命中含 `[supersedes `；provenance = 命中的旧卡是否带 `[superseded by ` 标记与真相一致）。
- 测试 `tests/test_replay_gate_transparency.py` 9 项（透明度收益豁免成本规则并晋升 / 透明度回退拒绝 / 全测或全不测防挑样本 / 非法值与旧版本标签拒绝 / 未测量保持 v2 行为 / 序列化与均值 / 端到端晋升 / 无 scorer 未测量且按 v2 拒绝 / 畸形 scorer 抛 `OfflineRSIError`）；全量 `pytest tests -q --no-cov` **2166 passed**、ruff/mypy 干净。口径写入 `docs/algorithms/offline-rsi.md`、`docs/algorithms/coding-memory.md`、`docs/api-reference.md`、`docs/paper-mapping.md`、`docs/evaluation-runbook.md`、`docs/OPEN_ISSUES.md`（#7 标记已解决）。**边界**：两个透明度维度的测量口径只在合成语料上验证过；provenance 正确性在真实轨迹上的标定与阈值仍待真实语料（不声称提升，`official_score` 恒为 null）。

**续六（2026-12-08）**

- 第 10 项（判别器对照语料）**批量采集 + 测量完成**：四步管线全部确定性、无模型参与——① `contrast_chains` 从公开仓 git 历史挖真实 revert / 二次修复链 17 条（`This reverts commit` 正文标记或 `Revert "<subject>"` 主题回溯定原提交，二次修复 = revert 后触碰同一测试文件的提交最多 3 个）；② `contrast_runs` 在临时 worktree 逐 sha 真实运行 pytest（整文件测试、不按改动过滤——已验证已知对照 check `test_dist_filename` 并未被其链的 diff 文本改动，按改动过滤会漏掉靠库代码翻转的对照）；③ `contrast_collect` 写 38 份新回执、12 份既有保留、23 个失败如实记 errors（babel 依赖漂移居多），挖掘对照组 **2→16**（attrs 4 / click 10 / packaging 1 / platformdirs 1，全部是真实 FAILED/PASSED 翻转）。④ 测量发现单相位回执的结构性缺口并修复：失败判定行只有落在补丁前（`before_test` span）且会话内存在通过事件（建卡）时才对判别器可见，全失败会话的失败证据完全不可见——这解释了单相位重建下 `groups_contrast_available` 停在 2（相反对被相位切开 + 失败侧不可见）。`contrast_two_phase` 把单相位回执升级为既有双相位口径（revision=该提交真实判定原样保留；task=按 check 摘取解决点——链上最晚 PASSED 提交——的真实运行判定行，逐行可追溯 resolution 映射；既有双相位回执原样复制），`contrast_corpus` 按组 check 从回执原文摘行（不改写）控制会话体量。实测 `benchmarks/results/contrast-corpus-batch2-1208.json`（`official_score: null`）：`groups_contrast_available` **12**、`triggered` 16、`notes_total` 52、`zero_output` 4、`notes_gt_zero_cases` 12（对照单相位重建的 2 / 16 / 5 / 14 / 2）。**4 个零输出均为 10–11 成员 click 大组被 `evidence_fields` 48 行证据预算截断**（只观测到 8 个 PASSED 成员、失败侧被截）——判别器输入预算的真实边界，如实记录不造数。结果文件：`contrast-collect-1208.json`、`contrast-two-phase-1208.json`、`contrast-corpus-batch2-1208.json`（既有 `contrast-corpus-1208.json` 与原始回执不动）。测试 `tests/test_contrast_chains.py` 7 项 + `tests/test_contrast_collect.py` 6 项（含真实 git 端到端）+ `tests/test_contrast_two_phase.py` 6 项；全量 `pytest tests -q --no-cov` **2183 passed**、ruff/mypy 干净。口径写入 `docs/evaluation-runbook.md`、`docs/paper-mapping.md`。**边界**：对照组 16 个仍是小样本，只证明验证指标可判别，不估计真实分布；四臂消融（第 5 项第四臂、区分力消融）仍未跑；链上全 FAILED 的 check 无通过态解决点、失败侧证据对判别器不可见（真实系统属性）。

**续七（2026-12-08）**

- 第 17 项（代码结构理解）**剩余半程完成**：新增 `src/dmsa/memory/coding/code_structure.py`——在证据代码文本上确定性 AST 推断三类结构关系：调用图 `calls`（函数限定名 → 被调名字链，`self.`/`cls.` 前缀归一，嵌套函数各归各作用域，不把嵌套函数体算进外层）、数据流 `flows`（返回值来源符号 → 函数；本地赋值一跳回溯、内建名剔除；`return y` 且 `y = helper(x)` 产出 `returns_from=helper`）、跨文件依赖 `imports`（`import`/`from` 目标模块，相对导入保留点前缀）。只做静态语法推断（getattr/反射动态目标不追踪），代码视图解析失败回退为空（与 `code_anchors` AST 失败回退同思路），单段文本最多 32 条结构边防日志放大。写入路径（`storage_write` / `consolidation_store`）经 `anchor_store.insert_structure` 自动把结构边写入 `code_relations`（rel_type：`calls_symbol` / `returns_from` / `imports_module`），与显式锚点关系一起被 `relation_window` 同目标扩展消费。测试 `tests/test_code_structure.py` 7 项（调用图作用域归属 / 数据流回溯与内建剔除 / 相对导入 / 嵌套函数隔离 / 解析失败为空 / 上限去重 / 落库去重与空目标剔除）；全量 `pytest tests -q --no-cov` **2190 passed**、ruff/mypy 干净、`.py` 均 ≤300 行。口径写入 `docs/api-reference.md`（「代码结构关系推断」节 + 关系类型清单更新）、`docs/algorithms/coding-memory.md`、`docs/paper-mapping.md`。**对检索质量与成绩的影响未重测**，不声称提升。**同轮收口**：`benchmarks/coding/contrast_corpus.py` 因增量超 300 行，按规范拆出 `contrast_mining.py`（挖掘与摘行），`mine` 等名字从 `contrast_corpus` 保持可导入。

**续八（2026-12-08）**

- 第 2 项（B3 四臂消融）**判别侧预检完成**：`benchmarks/coding/contrast_arms.py` 从对照语料真实判定行构造等长证据对（字符长度差 ≤5%，沿用 oracle-gate 口径）——臂3 = 同一 check 相反判定两行（能区分两个解释），臂4 = 同一 check 同状态两行（同源、不能区分）——每对走完整 `mem.add` 写路径后以 `selector.discriminate` 计数诊断笔记。实测 `benchmarks/results/contrast-arms-1208.json`（`official_score: null`）：臂3 **89/89 对 `notes>0`**（每对恰 2 条，共 178 条）、臂4 **0/228 对**，`arm3_minus_arm4_notes_gt_zero` = 89；笔记数确定性双峰（2 或 0），只以 `notes>0` 作判别侧信号。证据对全部取自真实回执判定行原文（只配对不改写），click 仓占 292/317 对。测试 `tests/test_contrast_arms.py` 3 项。**边界**：solver 侧整题净增（臂3 − 臂4，分仓库 bootstrap 95% 下界 > 0）需模型评测重跑，B3 完整结论仍缺该半程；对成绩的影响未重测，不声称提升。
- 第 20 项（`[episode]` 卡接成 PMD DAG 节点）**完成（确定性零依赖实现）**：新增 `src/dmsa/memory/coding/episode_dag.py`——经验卡升级为 `memory_lineage` 图的一等节点，`CodingMemory.dag_view(user_id, node_id, hops=2, as_of=None)` 以任一切片/经验卡为中心做双向遍历，返回 PMD 四个面：`parents`（派生来源链，沿 `DERIVED_FROM` 上溯）/ `children`（派生卡链，下行）/ `siblings`（与直接派生来源共派生的其它节点）/ `versions`（`SUPERSEDED_BY` 取代链，旧 → 新）+ 视图内具名边三元组。`hops` 限 1..8、视图节点上限 200、`as_of` 时间旅行不回溯（含中心节点，不可见抛 `LineageNotFoundError`）；原文表仍是唯一事实来源，不复制进 pmd 存储、不做语义推断。测试 `tests/test_episode_dag.py` 5 项（中心节点双向 / 取代链 versioning / 共源 siblings / 未知节点与超界 hops 抛错 / as_of 不回溯）。口径写入 `docs/api-reference.md`、`docs/algorithms/coding-memory.md`、`docs/paper-mapping.md`。**边界**：`MemoryLayer` 与 `CodingMemory` 仍未共享 pmd 存储记忆；对检索质量与成绩的影响未重测，不声称提升。
- 第 21 项（条件化冲突分支，离线）**确定性半完成**：`episode_versions` 增加 `cond` 列（旧库打开自动迁移），失效与取代只在同条件之间发生——失败判定只失效同条件的有效版本（`patch_key + cond` 定位），新卡只从同条件的已关闭前驱接 `SUPERSEDED_BY`；不同条件的卡并存为分支、互不取代。条件抽取零依赖：`coding/conditional_branch.py` 的 `event_conditions` 复用 kernel 观测抽取器，只认验证消息里的显式观测行（口述条件句「跨租户价格错误」或 `metric=... <cond>=...` 行），同键异值视为条件歧义回退无条件；`active_branches` 按条件键列出同一补丁的有效卡。实现过程中发现口径边界：`actual=` 断言展开行按判定规则算失败，作条件载体会额外触发失效事件，条件句须用不含判定信号的口述形式（已写入算法文档）。测试 `tests/test_conditional_branch.py` 5 项（抽取归一与歧义回退 / 不同条件并存不失效不取代 / 同条件失效+取代 / 无条件语义不回归 / 分支列举）。口径写入 `docs/api-reference.md`、`docs/algorithms/coding-memory.md`、`docs/paper-mapping.md`。**边界**：隐式条件的语义抽取仍需模型（破零依赖部分未做），OPEN_ISSUES 4.4 的完整目标只完成确定性子集；对检索质量与成绩的影响未重测，不声称提升。

**续九（2026-12-08）**

- 第 18 项（七开关实测默认值）**实测半完成、默认值不改**：`benchmarks/coding/switch_corpus.py` + `switch_replay.py` 逐开关构造最小合成语料（每开关 2 例），单变量跑 `run_replay` + `offline-rsi-gate-v3` 配对检索回放。实测 `benchmarks/results/switch-replay-1208.json`（`official_score: null`）：`relation_window=3` recall 0→1（token +63.2%）、`observation_weight=1` 0.5→1（+116.3%，配对观测笔记送达）、`slot_packing=1` 0.75→1（token −1.1%，唯一预算合规项，trigger/location/validation 槽位装包生效）、`applicability=1` 0.5→1（−13.5%，拒答诊断替换误用组）、`lineage_window=1` 取代送达 0→1（gate v3 通过，+26.6%）；`verification_weight=1.0` 与 `history_chain=2` 命中集不变（机制探针分别为补丁源切片 +0.0025 分、`[history-chain]` 回执送达），门禁如实拒绝。**语料全部是自建最小对照，只证明机制可判别，不构成默认值证据**：七项默认值保持 `0`，`api-reference` / `OPEN_ISSUES` / `paper-mapping` / `coding-memory.md` / `diagnostic-evidence.md` / `offline-rsi.md` / `coding-memory-guide.md` / `design/coding-memory.md` / `design/vertical-domain-memory-evaluation.md` / `method-card.md` 每处提及补「需手动开启」标注（docs/note 为带日期的历史快照，不回写）；OPEN_ISSUES #3 与 P0 行按「标注路线」结案。口径写入 `docs/evaluation-runbook.md` / `docs/paper-mapping.md`。测试 `tests/test_switch_replay.py` 5 项。**改默认值仍待真实语料上的配对净增与预算合规（token ±5%）证据；对成绩的影响未重测，不声称提升**。附带发现（如实记录、未改行为）：`code_structure.extract_structure` 的 AST 路径只对纯代码/差分视图生效，散文+围栏代码块的消息式正文解析失败按设计回退为空（锚点走正则、结构边为空）。

**续十（2026-12-08）**

- 第 11 项（信任入环）**完成（确定性实现 + 合成语料配对回放，`trust_weight` 默认仍 0.02）**：`coding.trust.trust_state` 把观测计数归类为条目状态（淘汰 > 争议 > 可信 > 中性；连续反驳 ≥2 且超过正向证据才判 `disputed`，单次反驳只降排序乘子、不改状态），`MemoryStat.to_dict()` 附带 `state`，`MemoryGovernance.states(user_id, chunk_ids, repo="")` 按 ID 查询。状态进入四条决策路径：**装包**——`evidence_pack.build_hits` 争议条目与已淘汰条目一样不进证据交付（原文仍可按 ID 追溯）；**合并**——`consolidation_service` 把争议/淘汰切片剔出合并与迁移来源，被反复反驳的经验不借派生条目升格；**淘汰**——`trust_store.evict_below`/`forget` 把争议状态本身当淘汰信号（不受 `floor` 保护，仍受 `min_age_days` 门槛，活跃使用中的争议条目不被立刻清掉）；**冲突处理**——`conflicts_payload` 列表逐条附带双方 `states`（仲裁方能先看到哪一侧已被反复反驳），仲裁结论照旧写回信任计数。`benchmarks/coding/trust_replay.py` 从 `trust_weight=0.02` 逐档（0.05 / 0.1 / 0.2 / 0.5）配对回放，实测 `benchmarks/results/trust-replay-1208.json`（`official_score: null`）：「信任调整导致的换位率」四档均 0.5（2 例中 1 例交付顺序改变、命中集不变、token 584→584 预算合规、gate v3 全过），确认条目调分增量随权重单调（+0.000394 → +0.00105 → +0.002363 → +0.006301），合成语料上 ndcg 0.75→0.82/1.0。**语料是自建合成对照，只证明机制可判别，不构成默认值证据**：`trust_weight` 默认值保持 `0.02`，更大权重「需手动开启」。测试：`tests/test_memory_governance.py` +5（状态分类 / to_dict state / states 映射 / 争议装包剔除+单次反驳保留 / 争议淘汰不受 floor 保护+年限门槛）、`tests/test_consolidation_transfer.py` +3（合并与迁移剔除争议来源+单次反驳仍可合并）、`tests/test_coding_memory_mcp_conflicts.py` +1（冲突列表 states 端到端）、`tests/test_trust_replay.py` 4 项。全量 `pytest tests -q --no-cov` **2221 passed**、`ruff check src tests benchmarks` / `mypy src` 干净、`.py` 均 ≤300 行。口径写入 `docs/api-reference.md`、`docs/algorithms/coding-memory-extensions.md`、`docs/paper-mapping.md`。**对成绩的影响未重测，不声称提升**。

**续十一（2026-12-08）**

- 第 4 项（三类针对性噪声）**检索侧半完成**：`benchmarks/coding/targeted_noise.py` 为同名异义 / 过时版本 / 相反条件三类干扰各构造确定性合成配对语料（每类 2 例：gold 正确切片 + 一条高词面重合的针对性干扰切片；干扰均无取代/条件标记，对应真实语料里的无标注干扰），默认策略同题检索统计「误导记忆率」（干扰排在 gold 之前或 gold 缺席）与「最差噪声切片」（取得最好名次的干扰）。实测 `benchmarks/results/targeted-noise-1208.json`（`official_score: null`）：**过时版本误导率 1.0**（旧版修法在两例中都排在现行修法之前，最差噪声切片即该类：noise_rank=1 / gold_rank=2），同名异义 0.0、相反条件 0.0，三类合计误导率 0.3333（2/6），gold recall@5 三类均 1.0。测试 `tests/test_targeted_noise_bench.py` 5 项（结构与 null official_score / 误导率与配对数一致 / 名次不越界 / 最差噪声切片口径 / 运行确定性）。全量 `pytest tests -q --no-cov` **2224 passed**、ruff/mypy 干净、`.py` 均 ≤300 行。口径写入 `docs/algorithms/coding-memory-extensions.md`、`docs/paper-mapping.md`。**边界**：合成语料只证明三类干扰可判别、可复现，不估计真实分布；真实仓挖掘的针对性干扰语料、以及解题器侧任务损失（模型评测）仍未做——检索侧误导率不等于任务成功率影响，**不声称提升**。

**续十二（2026-12-08）**

- P1 首行（hybrid 固化为默认检索配置 + `single-session-preference` 短板单独报告）**完成（工具与报告侧）**：`benchmarks/vertical/cli.py` 新增 `default_arms(embedder_kind)`——配置 `--embedder tei|ollama` 时默认臂为 `("hybrid", "sparse", "sparse_as_of", "recency")`（hybrid 首位 = 默认检索配置），无 embedder 回退纯稀疏臂，未知种类抛 `ValueError` 不猜测；`--arms` 显式传入仍完全覆盖默认。产品侧 `SearchPolicy.dense_weight` 默认 1.0 本来就是 hybrid，**未改任何产品默认值**。`benchmarks/vertical/shortboard.py`（+ `shortboard_config.py` / `shortboard_render.py`，按 `qa_config` 先例拆分防循环导入、全 ≤300 行）从三份既有落盘产物**只读**生成短板报告（复用 `qwen_summary`，与最终汇总同口径）：默认检索配置配对证据（R@5 sparse 0.706 → hybrid 0.942（Δ23.6pp）、e2e 0.216 → 0.286（Δ7.0pp）、500 题配对 McNemar p=0.000187：both 83 / sparse-only 25 / hybrid-only 60 / both-fail 332）、六题型分题型 R@5 与 e2e 全表、以及 `single-session-preference` 专项短板（R@5 0.30 → 0.6667，距最佳题型仍差 32.0pp；substring e2e 0 → 0——**该题型为偏好题，e2e 口径恒 0**，改以 preference 指标计分：prefer_hit_rate 0.1333 → 0.30、scorable-only 0.1333 → 0.5625，n=30）。落盘 `benchmarks/results/vertical-single-session-preference-shortboard-1208.json` + `.md`（`official_score: null`，既有结果文件一律未动）。数字全部来自既有产物、未重跑模型；+24pp 口径属 `vertical-longmemeval-hybrid.json`（nomic 0.946），Qwen3-TEI 版为 +23.6pp（0.942），两份产物并存不合并、不平均。测试 `tests/test_vertical_shortboard.py` 3 项 + `tests/test_vertical_cli.py` 3 项（默认臂含/不含 embedder/未知种类）；全量 `pytest tests -q --no-cov` **2235 passed**、ruff/mypy 干净。口径写入 `docs/evaluation-runbook.md`（默认检索配置段 + step 7 命令）、`docs/paper-mapping.md`。
- 第 22 项（ANN vs 精确扫描）**工具半完成**：`benchmarks/coding/ann_vs_exact.py` + `ann_corpus.py`（Qdrant 本地模式 ANN vs SQLite 精确扫描同题对照，10k/100k/1M 三档 P95 曲线与配对召回），测试 `tests/test_ann_vs_exact_bench.py` 5 项；**10k/100k/1M 实测运行中尚未落盘**，1.8B token 规模压测未做。落盘后补实测曲线数字。

**续十三（2026-12-08）**

- 第 26 项（多模态三档对照扩样 + OCR 置信度降级标注 + 字段正确率分档）**完成（工具与合成夹具实测侧）**：新增 `benchmarks/coding/visual_tiers.py`——4 个字段值（CODE41/CODE87/CODE53/CODE96）× 2 渲染档（clean / degraded：字号 20 + 半分辨率往返）共 **8 张**确定性合成截图（纯 PIL 渲染，同版式，自带真值词框 `TICKET`/值/`STATUS`/`READY`），取代此前两张图；`annotate()` 以「真值字段是否被识别」为 OCR 置信度降级代理（Windows OCR 无置信度分数），任一字段缺失即 `ocr_degraded` 并逐项列出缺失字段；`field_accuracy()` 按渲染档汇总字段恢复率。`benchmarks/coding/windows_ocr_baseline.py` 接入 8 张夹具（真 WinRT OCR 词框），行增 `render`/`ocr_degraded`/`fields_missing`，报告增 `ocr_annotations` 与 `field_accuracy_by_tier`，默认输出改为 `visual-windows-ocr-tiers.json`——**旧结果 `visual-windows-ocr.json` 未覆盖**；`visual_baseline.py`（mock 真值框基线）同步扩到 4 值。
- **实测**（真 Windows OCR，落盘 `benchmarks/results/visual-windows-ocr-tiers-1208.json`，`official_score` 无、本地代理指标）：8 图 24 行；**两档字段正确率均为 0.75**（各档 4 图 16 预期字段 / 12 找到）；失败模式两档全同：词标 `TICKET` 被切分误读为 `T`/`℃`/`KET` 三段（真 OCR 失败模式，非夹具构造），降级标注因此 8/8 触发——即**本合成降档未诱发额外字段损失，不声称任何提升或退化差异**；值字段 CODE41–96 四值 × 两档全部识别，`exact_detected_crop` 正常。mock 真值框基线 `benchmarks/results/visual-baseline-4values-1208.json`：4 值 12 行，`exact_crop` 全真（口径同旧版）。
- 测试 `tests/test_visual_tiers.py` 7 项（夹具确定性与键一致 / 全命中不降级 / 空 OCR 全缺失 / 仅缺值字段 / 分档分开统计 / 分母 0 返 None 不补零 / 降档像素不同而真值框一致）；ruff 干净、mypy 243 文件干净、全量 pytest 全绿。口径：合成夹具仅证明降级标注与字段分档机制端到端可判别，不代表真实分布，不声称提升；字段正确率分档实测数字随 `visual-windows-ocr-tiers-1208.json` 落盘存证。

**续十四（2026-12-08）**

- 第 5 项 / P0 第 3 行「把 13 例 oracle 标注接进 independent-cohort」**接入完成**：新增 `benchmarks/coding/oracle_cohort_join.py`，按 `(repo, task, noise)` 把 `oracle-labels-1205.json` 折进 cohort 报告行——`oracle` 从字符串 `missing_human_label` 变为机器可判定的 `human_labelled` / `oracle_only` / `missing_human_label`，`equal_length_control` 随行携带 `oracle_gate.admit` 的准入结论（第四臂只在 `admissible_for_equal_length_control` 为真的行上成立）。落盘 `benchmarks/results/independent-cohort-oracle-1208.json`（8 行：5 `human_labelled`、1 等长可入）与 `cattrs-cohort-oracle-1208.json`（8 行：8 `human_labelled`、4 等长可入），合计 13/5，与 `oracle-gate-binding-1208.json` 逐项一致；**两份输入产物只读未改**。测试 `tests/test_oracle_cohort_join.py` 3 项（正常接入且输入不被改写 / 缺 cases·rows 抛 ValueError / oracle_only·缺标注·超容差不冒充）。剩余：第四臂 solver 侧评测执行（挂在 P0 第 1 行解题器配置、即决定 #2 之后）与候选池补齐（`no_control_group_labelled` 的 item 需要新的人工对照标注，不是工具能补的）。
- 第 28 项复验再确认：全量 `pytest tests -q --no-cov` 在默认 tmp 与 `--basetemp C:/tmp/ptb-alt` 两种位置均 **2242 passed**；全仓 `src/tests/benchmarks` 的 `.py` 超 300 行文件数 0。
- P1「归因审计」的降级口径确认：`docs/paper-mapping.md` / `evaluation-runbook.md` / `docs/algorithms/` 中竞品（mem0 / zep / letta / a-mem）提及全部限定为依赖缺失/skipped/未做，只主张自身字段级绑定率，无越权对照声明——无需改动即满足该行的「否则」分支。
- 第 22 项（ANN vs 精确扫描）**实测分段重跑中**：先前后台 worker 在未落盘前死亡（该工具只在结束时写文件），已改成分段执行——`--sizes 10000,100000` 先保证落盘 `benchmarks/results/ann-vs-exact-1208.json`，`--sizes 1000000` 尽力而为单独落盘 `ann-vs-exact-1M-1208.json`（Qdrant local 模式 >20k 点有官方告警，1M 档可能超时，超时如实记为未落盘）。数字落盘后补。

**续十五（2026-12-08）**

- **P0 第 1 行新增实测证据（观察外部并行工作落盘，产物未改写）**：`benchmarks/results/budget-ablation-1208-8b.json`（未跟踪文件）用 `qwen3:8b` Q4_K_M 重跑编码解题器预算消融，`base`（first_limit 256）与 `out768`（first_limit 768）各 8 行：首轮完整 7/8 → 8/8、可应用均 5/8、`passed` **均为 0**；失败类别 `used_file_only` 5–6、`evidence_present_but_unused` 2，`evidence_truncated` 8/8（证据预算 256 全部截断）。结论：**换 8B 也未达到「baseline_pass 显著 > 0」**，输出预算 768 只买来「首轮完整 8/8」（与 1206 的 256→512 结论同型）；P0 第 1 行剩余杠杆是决定 #2（`replacement` 收紧档 600→610）或换 14B，均属「需要你决定的」范围，solver 侧整题净增仍不可测。该产物无 `official_score` 字段（外部并行产物，按红线不改写）。
- 本 session 两份视觉基线产物补写 `official_score: null` 与 `metric_scope`（写入器更新后重生成同路径 `visual-baseline-4values-1208.json` / `visual-windows-ocr-tiers-1208.json`，数字复现不变：两档字段正确率均 0.75）。
- 全量门禁复核：`pytest tests -q --no-cov` **2245 passed**（2242 + `test_oracle_cohort_join.py` 3 项），ruff 干净。

**续十六（2026-12-08）**

- 第 22 项（ANN vs 精确扫描）**10k/100k 实测落盘**：`benchmarks/results/ann-vs-exact-1208.json`（`official_score: null`，确定性哈希嵌入 64d 合成语料、每题植入 2 条目标切片、20 题）。配对同题对照（2k 切片）：exact/ANN R@5 均 **0.975**、top-5 重合均值 0.96（19/20 题 top-5 成员有差异，排序尾部换位）；P50 42.6ms vs 41.7ms、**P95 43.7ms vs 75.8ms**（小规模下 ANN P95 反而更差）。延迟曲线：10k 切片 exact P50 408.0ms / **P95 426.9ms**，ANN P50 207.6ms / **P95 218.1ms**，入库 46.4s；100k 切片 exact P50 4764.5ms / **P95 4997.6ms**，ANN P50 2132.9ms / **P95 2222.9ms**，入库 570.6s（Qdrant local 模式 >20k 点官方告警在案）；两档 recall exact/ANN 均 0.975/0.975。100k 已顶到 `dense_scan_limit` 上限（最大 100000），1M 档的精确侧按产品既有边界应记录 `DenseScopeTooLargeError` 而不是绕过。**1M 档分段运行中未落盘**（`ann-vs-exact-1M-1208.json` 待定），**1.8B token 规模压测未做**；口径：合成语料只证明两条通路可对照，真实语料召回一致性与生产容量不作结论。旧的「实测运行中未落盘」状态以本条为准。

**续十七（2026-12-08）**

- 第 4 项**真实仓干扰语料落盘**（解题器侧仍未做）：新增 `benchmarks/coding/real_repo_noise.py`，从 lab 真实仓 git 历史按确定性规则挖三类干扰配对——同名异义（跨文件同名函数，查询点名 gold 侧模块）、过时版本（同文件同函数的 git 历史旧版实现，gold 为 HEAD）、相反条件（真实提交 diff 里被翻转的比较条件行，仅 `.py` 源文件，gold 为翻转后）。干扰文本原样挖出、不带取代/条件标记；配对消息以首个差异行为中心等半径开窗（≤1500 字符，保证单切片与差异必在窗内），与合成版同口径测量误导记忆率与最差干扰切片。实测 `benchmarks/results/real-repo-noise-1208.json`（`official_score: null`，查询 = 挖出时的提交主题或模块+符号问法）：**同名异义 4 对误导率 0.25**（1/4：`__call__` 干扰 rank 1 / gold rank 2），gold recall@5 = 1.0；**过时版本 4 对误导率 0.0**（gold 全部 rank 1，干扰均值 rank 1.5）；**相反条件仅挖到 1 对**（markupsafe `tests/conftest.py` 的 `if sys.version_info >= (3, 13):` ↔ `< (3, 13):`，主题 "style changes"），该对 **gold 与干扰都没进 top-5、`both_sides_missed=1`**——检索只回了查询回声切片，是真实的单行条件改动召回缺口，不解读为「不误导」。可用仓 3 个（cattrs/itsdangerous/markupsafe，HEAD 固定在报告 `repo_heads`）；flask/flask-shallow/werkzeug/werkzeug-shallow 四仓 HEAD 不可用（`fatal: Needed a single revision`，外部既有状态未修复），跳过原因记录在 `skipped_repos`。测试 `tests/test_real_repo_noise.py` 6 项（三类挖矿映射 / 报告形状 / 空仓零配对不除零 / HEAD 损坏仓跳过 / 算符翻转与语法容错 / 首差异锚定开窗）。工具迭代过程：首版跑出的 opposite_condition 对来自 `uv.lock` 锁文件翻转，已按 `.py` 过滤排除后重跑落盘；扫描深度 40→200 提交才在真实 `.py` 里挖到条件翻转对。**边界**：每对独立 scope 的最小对照，检索侧误导率不等于解题器任务损失；样本量小（4/4/1），不估计真实分布，**不声称提升**。
- 第 22 项 1M 档截至本条**仍在入库未落盘**（`ann-vs-exact-1M-1208.json` 待定，Qdrant local 模式入库速率 ~100k/95min）；落盘或超时后以续十八为准。
- 本轮完成度审计（工具可为部分）：已完成/可验证——1、3（冻结+零重叠核对）、5（oracle 接入半）、9、11–15、17、19、20、25、26–30、4（语料半）、22（10k/100k）；**仍受阻**——2/3/4/7/10/16/18/21 的解题器半与 P0-1/P0-3 solver 侧（均卡在「用户决定 #2 首档回退上限 600→610」或 14B 模型）、6（RSI 发布证据不足）、8（依赖）、24（人工标注 0/30）、22 的 1M/1.8B 档、23（计划搁置）、4 个「需要你决定的」事项（未代做）。

**续十八（2026-12-08）**

- 第 22 项 **1M 档超时未落盘**：`ann-vs-exact-1M-1208.json` 未生成（工具在运行结束才写盘），后台任务 2 小时上限被停，终止时 Qdrant local 模式仍在 upsert（>20k 点官方告警在案）；按 100k 档入库 570.6s 的实测速率推算 1M 入库远超预算，属「Qdrant local 模式在该规模下不可用」的诚实测量结论，非零结论。1M/1.8B 档需要 Qdrant Docker/Cloud 或更长后台预算，留待后续；既有 10k/100k 落盘数字不变。
- 第 4 项工具拆分收口：`real_repo_noise.py` 386 行超 300 行红线，挖矿逻辑拆出为 `benchmarks/coding/real_repo_mine.py`（258 行），测量侧 `real_repo_noise.py` 140 行；拆分后复跑同一 lab，三类数字与续十七逐项一致（homonym 4 对 0.25 / outdated 4 对 0.0 / opposite_condition 1 对 `both_sides_missed=1`）。
- 全量门禁复核（拆分后）：`pytest tests -q --no-cov` **2251 passed**（2245 + `test_real_repo_noise.py` 6 项），`ruff check src tests benchmarks` 干净，`mypy src` **Success: no issues found in 243 source files**。红线遵守：未删改既有结果（`benchmarks/results/` 历史产物未动，仅新增本 session 产物）、未放宽门禁、未伪造数字、未 commit、未 push；4 个「需要你决定的」事项均未代做。

**续十九（2026-12-08）**

- 第 3 项独立确认集扩样收口：新工具 `benchmarks/coding/independent_expand.py`（候选 = 测试 AST 有变更的公开提交标题，父版失败 / 任务版通过双向标定 `base=1, gold=0` 才算 ready，历史须同时具备词面重叠与零重叠祖先组；每批写**新的**冻结计划文件，既有文件不动，`freeze` 幂等、内容不一致报 `DMSAError`）+ `tests/test_independent_expand.py` 4 项。六批实测：b1 boltons+humanize quota2 → 8 配对（1m32s）、b2 tenacity+toolz+sortedcontainers quota3 → 6（3m6s，toolz/sortedcontainers 零产出）、b3 blinker+jmespath+bidict+cachetools quota4 → 17（9m4s，bidict 零产出）、b4 boltons+humanize quota6 → 24（3m45s）、b5 boltons quota11 → 22（4m8s）、b6 humanize quota7 → 14（2m44s）。
- 统计口径：候选为确定性前缀（b5 ⊃ b4 ⊃ b1（boltons）、b6 ⊃ b4 ⊃ b1（humanize）），按 `(repo, revision)` 去重后并上旧 `independent-plan.json`（4 配对）与 `cattrs-plan.json`（4 配对），共 **67 配对 / 9 仓**（boltons 22、humanize 14、cachetools 7、jmespath 7、tenacity 6、cattrs 4、blinker 3、markupsafe 2、itsdangerous 2），子项 **dev/bug 16、dev/feature 18、holdout/bug 17、holdout/feature 16**——P0-3「每子项 ≥16 配对、跨 ≥4 仓」语料侧达标。筛选逐条落各文件 `screening`（含 humanize 历史测试语法错误的 `infra: SyntaxError` 行），全部入计划配对标定 base=1/gold=0。
- 文档同步：`benchmarks/coding/README.md` 新增「独立确认集扩样」小节；`docs/evaluation-runbook.md` 新增批次表与去重口径。全量门禁复核：`pytest tests -q --no-cov` **2255 passed**（2251 + 4），`ruff check src tests benchmarks` 干净，`mypy src` **Success: no issues found in 243 source files**。
- 红线遵守：既有结果与旧冻结计划文件未动（b1–b6 全部为新增文件）、未放宽门禁、未伪造数字、未 commit、未 push；4 个「需要你决定的」事项均未代做。第 3 项解题器侧测量仍卡在「首档回退上限 600→610」决定与 14B 模型档。

**续二十（2026-12-08）**

- 第 18 项七开关真实语料配对回放收口：新工具 `benchmarks/coding/switch_replay_real.py` + `tests/test_switch_replay_real.py` 6 项。语料 = 8 份冻结计划（ext b1–b6 + 旧两份）的 134 例（67 任务 × 2 噪声条件、9 仓），查询为真实提交标题，金标 = 相关条件轮次实际产出的全部切片（干扰轮次排除），逐开关单变量配对回放（默认 vs 开启，`run_replay` + `offline-rsi-gate-v3`）。
- 实测（`official_score: null`，`benchmarks/results/switch-replay-real-1208.json`）：基线 mean recall 0.5040 / mean NDCG 0.5988（仅相关组 0.6032、含干扰组 0.4049）。仅 `relation_window=3` 有方向性微增：recall 0.5087（+0.47pp）、NDCG 0.6006、含干扰组 0.4142（+0.93pp）、交付 token +1.7%（±5% 预算合规）、命中集有变化，但门禁 v3 **未过**——逐例归因 1 例召回回退、2 例 NDCG 回退、9 例无收益却变贵（有严格改善样本，但不满足「逐例不回退 + 无收益样本不许变贵」）。其余 6 开关（`verification_weight` / `observation_weight` / `slot_packing` / `history_chain` / `applicability` / `lineage_window`）命中集零变化、召回与 NDCG 零净增（`history_chain` 仅 +2.2% token 送达链回执）。
- 结论：无任何开关满足「真实语料配对净增 + 门禁」，与合成语料结论合并后**默认值定值为保持 `0`**、文档逐处「需手动开启」；`relation_window` 的噪声组微增只作方向性记录，留待解题器侧证据后再议。文档同步：`docs/evaluation-runbook.md` 与 `benchmarks/coding/README.md` 新增真实历史语料回放小节。
- 全量门禁：`pytest tests -q --no-cov` **2261 passed**（2255 + 6），`ruff check src tests benchmarks` 干净，`mypy src` **Success: no issues found in 243 source files**。红线遵守：未删改既有结果、未放宽门禁、未伪造数字、未 commit、未 push；4 个「需要你决定的」事项均未代做。

**续二十一（2026-12-08）**

- 第 17 项剩余半程（AST 结构关系对检索质量的影响）收口：新工具 `benchmarks/coding/structure_replay_probe.py` + `tests/test_structure_replay_probe.py` 2 项。方法 = 同库消融：真实历史语料（同续二十的 134 例、9 仓）先测「AST 边在场」，再删除 `code_structure` 写入的 calls_symbol / returns_from / imports_module 三类 `code_relations` 边复测，交叉默认与 `relation_window=3` 两臂（默认策略不消费关系扩展，差异应集中在关系扩展臂）。
- 实测（`official_score: null`，`benchmarks/results/structure-replay-probe-1208.json`）：**可删 AST 边 = 0**，两臂消融差异恒 0（默认臂 0.5040/0.5988、关系臂 0.5087/0.6006，与续二十逐项一致）。根因：`extract_structure` 只对整段可解析的纯 Python 文本产出边，而对话式历史切片（正文 + 围栏代码块）解析失败走空回退——**AST 默认路径在该真实语料上不产出任何结构边，检索影响为零**。续二十 `relation_window` 的 +0.47pp 微增可全部归因于正则锚点关系（touches_file / defines_symbol / defines_at）。
- 诚实结论与后续：第 17 项「影响未重测」以负结果收口（影响实测为零而非未测）；要让 AST 结构路径在对话式切片上生效，需扩展代码视图解析（识别围栏代码块），属算法改动、需同步 `docs/paper-mapping.md` 与 `docs/algorithms/*.md`，本 session 未做、未自作主张改。全量门禁：`pytest tests -q --no-cov` **2263 passed**（2261 + 2），`ruff check src tests benchmarks` 干净，`mypy src` **Success: no issues found in 243 source files**。红线遵守同前。

**续二十二（2026-12-08）**

- 兑现续二十一留下的算法改动：`code_structure.py` 代码视图解析补强为三层——围栏代码块逐块成视图 → diff 还原整段视图 → 整段解析失败时按顶层 `def`/`class` 切块逐块解析（统一 diff 还原出的多是函数中部截断碎片，只有带完整 def/class 头的块才可能成边，纯中部碎片保持无边的诚实空回退）。纯 Python 整段可解析路径行为不变；`tests/test_code_structure.py` 增至 12 项（新增围栏出边 / 围栏逐块独立解析 / 切块上限去重 / diff 含 def 头出边且 `-` 侧行不成边 / 中部碎片无边 5 项）。
- 三阶段实测（`benchmarks/results/structure-replay-probe-1208*.json` 三份并存、旧的不改）：① 初版 `structure_edges_deleted = 0`（续二十一）；② 只补围栏解析后该语料仍 0 边——追查发现冻结历史的代码形态是统一 diff 片段（2104 条消息仅 12 条含 ``` 且皆为 doctest 噪声），围栏路径根本吃不到；③ 再补 def 切块后 657 条唯一消息中 32 条产出 87 条边、写入切片侧 212 条。消融（删 212 条边前后对比，默认与 `relation_window=3` 两臂）**边际影响仍为 0**：134 例金标的 top-5 召回与 NDCG 逐位不变。
- 结论：AST 结构路径现已在 diff 片段历史可判别、数据面完整（机制从「完全不触发」修复为「真实产出边」），但该语料检索侧收益实测为零，**不声称提升**；三份探针产物均为 `official_score: null` 代理指标。`docs/algorithms/coding-memory.md` 与 `docs/paper-mapping.md` 已同步算法描述与实测口径。
- 全量门禁：`pytest tests -q --no-cov` **2268 passed**（2263 + 5），`ruff check src tests benchmarks` 干净，`mypy src` **Success: no issues found in 243 source files**。红线遵守：三份探针产物与全部历史结果并存未改写、未放宽门禁、未伪造数字、未 commit、未 push；4 个「需要你决定的」事项均未代做。

**续二十三（2026-12-08）**

- 续二十二的门禁声明复核：mypy 实际报 1 处（`code_structure.py` 的 `candidates` 推断为 `tuple[str]` 后赋 `tuple[str, ...]`），补类型标注后 `mypy src` **Success: no issues found in 243 source files**、ruff 干净——续二十二的 mypy 声明自此有当前状态证据支撑（声明在先、复核补修在后，如实记录）。
- P1「归因审计」行的「否则」分支逐文件核实：`attribution_audit.py` docstring 带 BPMA 记录级五类查询 vs 字段级绑定的边界声明；`docs/paper-mapping.md` / `docs/algorithms/` 零竞品（mem0 / zep / letta / a-mem）对照声明，`evaluation-runbook.md` 的归因均为自身系统口径；竞品 4 家全 `skipped` 无对比数字——「只主张自身字段级绑定率」成立，该行按降级口径收口，无需改动。
- **item 22 的 1M 档收口（服务端曲线）**：本地模式 1M 档两次后台跑均触及 2 小时命令上限（`ann-vs-exact-1M-1208.log` 仅告警），根因二：① Qdrant local 入库速率超线性劣化（10k 46.4s → 100k 570.6s）；② `localhost` 先解析 `::1` 而 Docker 端口只发布在 `127.0.0.1`，每请求悬挂约 10 秒才回退（同客户端 `127.0.0.1` 字面量 1000 点 upsert 26ms）。给 `benchmarks/coding/ann_vs_exact.py` 加 `--qdrant-url` 服务端模式（报告记 `qdrant_backend: server|local_file`，缺省行为不变；`tests/test_ann_vs_exact_bench.py` 补 url 分支测试），Docker `qdrant/qdrant` 映射 `127.0.0.1:42817`（按约定非常用端口）重跑三档 → 新产物 `benchmarks/results/ann-vs-exact-server-1208.json`：10k/100k 双臂 R@5 均 0.975（exact P95 427.1/4530.6ms vs ANN P95 42.4/43.2ms）；1M 档入库 2570.3s、ANN P95 43.8ms、exact 按设计 `dense_scope_too_large_by_design`，**ANN R@5 = 0.0**。
- 1M 档 R@5=0.0 归因探针（服务端实测，记录于 runbook）：金标点完好在库——无过滤自查询 score=1.0 且 scope/payload 正确，`points_count` 1112000 与 2k+10k+100k+1M 对账一致；同一 scope 过滤下 `SearchParams(exact=True)` 精确检索金标排第 1-2 位（R@5=2/2）。即近似 HNSW 在 64 维哈希合成语料的近重复噪声簇（约 99 万条共享 9/10 词干）下图可达性失效，**非数据缺失、非排序竞争**；10k/100k 同过滤召回 0.975 不受影响。合成语料极端情形的机制发现，不外推生产容量结论、不声称提升。
- 文档同步：`docs/evaluation-runbook.md`（服务端模式用法、两个环境坑、三档数字与归因）、`docs/paper-mapping.md`（ann_vs_exact 括注扩展）、`benchmarks/coding/README.md`（命令示例）；第五节 item 22 标记行更新为三档落盘 + 归因 + 1.8B 未做。
- 全量门禁：`pytest tests -q --no-cov` **2269 passed**（2268 + 1），`ruff check src tests benchmarks` 干净，`mypy src` **Success: no issues found in 243 source files**。红线遵守：服务端结果为新文件、`ann-vs-exact-1208.json` 与 `ann-vs-exact-1M-1208.log` 等历史产物并存未改写、未放宽门禁、未伪造数字、未 commit、未 push；4 个「需要你决定的」事项均未代做。

**续二十四（2026-12-09）**

- 四个「需要你决定的」事项用户拍板（2026-12-09）：① `ev512_out512_window` 4 行残缺载荷**暂不重跑**（历史 strict 实验产物原样保留）；② 收紧档第一档 600→**提到 610**（接受 4 个 `max_length_600` 缓存回答因请求体指纹变化失联，缓存文件保留不删）；③ **加**「主路径已知失败」标记文件；④ 外部未提交改动**暂不提交**。
- 落实决策②③于 `benchmarks/coding/generation_cache.py`：`REPLACEMENT_CAPS = (610, 400, 200)`；新增 `known-failures.json` 标记（`_known_failures` / `_record_known_failure`，原子写入缓存目录）——原样档 3 次全部缺 usage 后记录请求指纹，重跑时跳过全部注定失败的原样请求、直接从收紧档起步；换模型或换端点后删除该标记文件即恢复原样重试。主路径请求体不变，只有原样档全败才走收紧档，既有缓存与既有结果文件不受影响；无 `replacement` 属性的 schema 仍保持原有错误文案（不含 fallback ladder）。`tests/test_generation_cache.py` 同步改档（600→610 断言）并新增标记记录/跳过 2 项测试，缓存复用测试改写为经标记零请求命中。
- 全量门禁（决策落实后复跑）：`pytest tests -q --no-cov` **2271 passed**（2269 + 2），`ruff check src tests benchmarks` 干净，`mypy src` **Success: no issues found in 243 source files**。
- P0 第 1 行剩余杠杆解锁后启动实测（跑批进行中，结果另行落盘）：`DMSA_BENCH_MODEL=qwen3:14b` + 首轮输出预算 768（臂 `out768`）+ 自动生效的 610 收紧档，跑冻结 factorial 8 题、flush deep，`benchmarks/coding/budget_ablation.py` 写新实验目录 `.experiments/budget-ablation-1209-14b` 与新结果文件 `benchmarks/results/budget-ablation-1209-14b.json`（产物无 `official_score` 字段，沿 1208-8b 口径、本地代理指标）。验证指标：`baseline_pass` 占比 / `applied` 比例 / `malformed_json` 首轮率——在数字落盘前不作任何提升声称。
- 红线遵守：4 项决策产物均为新文件或既有文件的规格内修改，历史结果（含 4 行残缺载荷与 4 个失效缓存条目）并存未改写、未放宽门禁、未伪造数字、未 commit、未 push。

**续二十五（2026-12-12）**

- P0 第 1 行 14B 全杠杆实测落盘（2026-12-09 跑批、本条补记）：`benchmarks/results/budget-ablation-1209-14b.json`（产物无 `official_score` 字段、本地代理指标，qwen3:14b，臂 `out768` = 证据 256 / 首轮 768，factorial 8 题、flush deep、决策②的 610 收紧档已生效但 `schema_fallback=0` 零触发）。结果：首轮完整 4/8、可应用 4/8、**passed 0/8**；失败模式首轮=最终：`malformed_json` 4（`undecidable_unparseable` 4，含 boltons 2 行 `done_reason=length`——14B 在 768 首轮预算下仍写不完）+ `applied` 4（`used_file_only` 2、`evidence_present_but_unused` 2，编辑未用证据或只改文件，测试全不过）。与 8B 两档（1208）同型：**输出预算只买首轮完整率，不买通过率**；610 收紧档在此批零参与。三项验证指标实测：`baseline_pass` 占比 **0/8**、`applied` 比例 0.5、`malformed_json` 首轮率 0.5。
- 「768+」下一档探查：新增 `out1024` 臂首跑（`benchmarks/results/budget-ablation-1209-14b-out1024.json`）8/8 全部 `incomplete_generation`，错误均为 `unsupported initial output allocation`——**solver 分配白名单只放行 (256, 384, 512, 768)**（`public_solver.py`），是配置拒绝而非 Ollama 故障；该文件如实保留为拒绝记录。修复：白名单补 1024（≥512 档单次生成、全额给首轮，按 P0 第 1 行「768+」杠杆），`benchmarks/coding/budget_arms.py` 补 `out1024` 臂，`tests/test_frozen_ablation.py` 参数化补 `(1024, [1024])`、`tests/test_budget_arms.py` limit 白名单扩 1024，13 passed。
- 1024 重测（新实验目录 `.experiments/budget-ablation-1209-14b-1024`，旧回执不删）输出 `budget-ablation-1209-14b-out1024-rerun.json`；首次启动因 Ollama 服务停机（WinError 10061，距上次启动隔 3 日）在 `version()` 即失败，重启 Ollama 后重跑中——数字落盘前不作提升声称。
- 全量门禁（臂表与白名单扩展后）：`pytest tests -q --no-cov` **2271 passed**，`ruff check src tests benchmarks` 干净，`mypy src` **Success: no issues found in 243 source files**。红线遵守：两份 1209 结果均为新文件、历史产物并存未改写、未放宽门禁、未伪造数字、未 commit、未 push。

**续二十六（2026-12-12）**

- `out1024` 重测落盘（`benchmarks/results/budget-ablation-1209-14b-out1024-rerun.json`，产物无 `official_score` 字段、本地代理指标，新实验目录 `.experiments/budget-ablation-1209-14b-1024`、旧拒绝回执不删）：首轮完整 6/8、可应用 6/8、**passed 0/8**；失败模式首轮=最终：`malformed_json` 2（boltons 2 行 `done_reason=length`——1024 首轮预算下仍写不完）+ `applied` 6（`used_file_only` 2、`evidence_present_but_unused` 4）。对比 out768：`malformed_json` 首轮率 0.5→0.25、`applied` 比例 0.5→0.75，**通过率恒 0**；610 收紧档两批均零触发（`schema_fallback=0`）。
- **P0 第 1 行杠杆阶梯收口（负结果如实记录）**：三档配置全部实测——8B base/out768（1208）、14B out768 + 610 收紧档（1209）、14B out1024（1212）——`baseline_pass` 均 **0/8**。输出预算只买「首轮完整率/可应用率」（256→768→1024：首轮完整 7/8→4/8→6/8、可应用 5/8→4/8→6/8），**不买通过率**；6/8 可应用编辑的测试判定全不过（只改文件未用证据 / 证据在场未用），瓶颈在编辑正确性与证据使用，而非预算或检索——与既有实测结论（「瓶颈在解题器与输出协议而非检索」）一致。32B 档受 8GB 显存约束未测。结论：**「baseline_pass 显著 > 0」在现有本地模型（8B/14B）与输出协议下未达成**，不声称提升、不伪造数字；P0 第 1 行的剩余开放面只剩 32B 档与输出协议改造，需另行决策。
- 门禁快照（外部并行施工的活树，如实标注口径）：本模块改动相关测试全绿——`test_budget_arms` 4、`test_frozen_ablation` 13、`test_generation_cache` 11、`test_ann_vs_exact_bench` 4；`ruff check src tests benchmarks` 干净、`mypy src` 243 干净。全量 `pytest tests -q --no-cov` 在活树上两次取样：第一次 2321 passed + 2 failed（`test_attribution_audit` 新旧断言矛盾，外部工作随即将其修复）、第二次 2329 passed + 1 failed（`test_independent_expand` 外部新建未跟踪模块，顺序敏感，单跑 4/4 过）——**两次失败均不在本模块改动范围**，属外部并行开发的在建状态，未代改、未回滚。
- 红线遵守：out1024 两份结果与全部历史产物并存未改写、未放宽门禁（测试白名单扩展仅为臂表/预算分配的规格内配套）、未伪造数字、未 commit、未 push。

**续二十七（2026-12-12）**

- **32B 档补测落盘**（`benchmarks/results/budget-ablation-1212-32b-out1024.json`，产物无 `official_score` 字段、本地代理指标，qwen3:32b Q4_K_M、臂 `out1024`、factorial 8 题、flush deep）：首轮完整 **8/8**（首次全写完——14B 写满 1024 仍未完稿的 boltons 题，32B 平均 252 token 简洁收尾），可应用 5/8，**passed 仍 0/8**。失败模式首轮=最终：`python_syntax` 3（boltons/humanize 3 行编辑无法落盘，`invalid_edit`）+ `applied` 5（`used_file_only` 4、`evidence_present_but_unused` 4，测试 exit 1/2 全不过，tenacity 2 行 `unscorable` exit 2）。`malformed_json` 首轮率归零，但通过率仍为零。
- **P0 第 1 行杠杆阶梯至此全测毕**：8B（base/out768）→ 14B（out768 / out1024）→ 32B（out1024），预算 256/512/768/1024 与 610 收紧档全部覆盖——`baseline_pass` 恒 **0/8**。失败模式随模型档位迁移：8B/14B 卡「首轮写不完 + 编辑不用证据」，32B 解决了截断却暴露出「编辑语法不合法 / 测试不过」；三档的可应用编辑无一通过目标测试。**结论不变且更清晰：瓶颈在编辑正确性（正确使用证据产出可通过测试的补丁），预算与模型规模只重塑失败形态、不改变通过率**；「baseline_pass 显著 > 0」在本地可测范围内未达成，不声称提升。剩余开放面是输出协议/编辑表示改造（如 hunk 级校验后置、oracle 式 diff 约束），超出「换模型/加预算」的既定杠杆，需另行立项决策。
- 行为补充证据：32B 下 610 收紧档仍零触发（`schema_fallback=0`）；`evidence_truncated` 8/8（证据预算 256 全截断）在三档模型下一致。
- 红线遵守：32B 结果为新文件，与 1208/1209 全部历史产物并存未改写、未放宽门禁、未伪造数字、未 commit、未 push。

**续二十八（2026-12-12）**

- 输出协议/编辑表示改造立项（续二十七留下的剩余开放面）：新增立项讨论稿 `docs/design/edit-surface-redesign-1212.md`（32B out1024 失败解剖、已试全部编辑表面的数字盘点、选项 A SEARCH/REPLACE / B 语句菜单 / C 行为+分支修复 / D 整文件重写（否决）、实验阶梯、4 个待拍板决策点）。实现 SEARCH/REPLACE 原文编辑协议：`benchmarks/coding/search_replace.py`（122 行，`schema=None` 自由文本、三标记块解析、SEARCH 唯一匹配限定已展示行、翻译为行区间编辑复用 `edit_application`）；`generation_cache` 支持自由文本请求（不带 `format` 键）；`public_solver.solve` 增 `search_replace` 参数与协议感知的完成度判定，修复反馈文案按协议分支、默认路径字节不变以保既有缓存请求指纹。`tests/test_search_replace.py` 7 项。
- **gold 可表达性 oracle 先行收口（确定性、不耗模型预算）**：新工具 `benchmarks/coding/edit_surface_oracle.py`（112 行，revision→task 真修复 hunk 抽取、测试文件改动单独计数排除、逐 hunk 判锚点/行区间是否落在展示面）+ `edit_surface_trials.py`（242 行，oracle/run 双模式、冻结计划指纹校验、按 (project, task, noise) 配对 out1024 基线）+ `tests/test_edit_surface_oracle.py` 7 项。实测（`benchmarks/results/edit-surface-oracle-1212.json`）：8 行冻结子集中只有 humanize ca892（`number.py:285+2` 行改）与 marshmallow 5761（`fields.py:713+1` 行改）的 gold 在「只编辑展示行」表面内可表达；boltons 673e（`strutils.py:61+1` 行未展示 + `1326+0` 插入锚点未展示）与 tenacity 815c（3 处插入锚点全未展示，`tenacity/__init__.py` 整文件不在展示面）**结构性不可达**——P0 第 1 行的 `baseline_pass` 在该冻结子集上的结构性上限是 4/8 行（2/4 任务），此前 0/8 阶梯把「编辑表面覆盖不足」与「模型失败」混为一体。由此在讨论稿新增最关键决策点：主主张收窄到可表达 4 行 / 放宽定位器按需补读 / 换题，三选一待拍板。
- 首跑崩溃与修复（如实记录）：32B 配对实测（sr + statement 双臂）首次启动在第一行首次生成即 `TimeoutError` 崩溃、0 行落盘。根因：`generation_cache._attempt` 硬编码 `timeout=360`，实测本机 32B Q4_K_M（6.4GB 显存 offload）prompt eval ~92ms/token、生成 ~0.36s/token，3k token prompt + 满 1024 输出最坏约 650s；且 `TimeoutError` 裸抛绕过 3 次重试。修复：`ATTEMPT_TIMEOUT = 1200`，网络失败（`OSError`）计为可重试且**不写 known-failures 标记**——只有请求全部到达服务端且全部缺 usage 才记确定性失败，防瞬时网络故障毒化重跑；`tests/test_generation_cache.py` 增 3 项（超时可重试、不可达不标记、网络/缺 usage 混合不标记）。
- 配对实测已重启（可续跑、逐行落盘）：sr + statement 双臂 × 8 行，配对 `budget-ablation-1212-32b-out1024.json`，证据种子取自 `budget-ablation-1212-32b` evidence，flush deep，产物口径同 1208-8b（无 `official_score` 字段、本地代理指标）。数字落盘前不作任何提升声称，结果另行补记。
- 全量门禁（本次改动后）：`pytest tests -q --no-cov` **2369 passed**，`ruff check src tests benchmarks` 干净，`mypy src` **Success: no issues found in 246 source files**。红线遵守：oracle 与全部新产物均为新文件、冻结计划指纹校验通过、历史产物并存未改写、未放宽门禁、未伪造数字、未 commit、未 push；2026-12-09 的 4 项拍板继续有效，讨论稿 4 个决策点待用户拍板、未代做。

**续二十九（2026-12-12）**

- 编辑表示配对实测收口（权威产物 `benchmarks/results/edit-surface-1212-32b-rerun6.json`，qwen3:32b，sr + statement 双臂 × 8 行，配对 `budget-ablation-1212-32b-out1024.json`，逐行落盘可续跑，产物无 `official_score` 字段、本地代理指标）：**sr 臂 `edited` 3/8**（boltons relevant、humanize relevant、humanize noisy）、statement 臂 `edited` 8/8（机制健全），**两臂 `pass` 均 0/8、对基线 `delta` 全 0**（基线 `baseline_pass` 0/8 复现）。
- **实测拆出五类系统性输出伪影**（逐类由缓存响应取证、确定性修复、每类配回归测试；`tests/test_search_replace.py` 7→24 项）：(a) 把展示面「N|」行号前缀抄进块内；(b) JSON 习惯引号转义（`\"` ×12、`\'` ×62，落地 `unexpected character after line continuation character`）；(c) 每行行尾字面量 `\n`；(d) 上下文行复述失真（改行精确、上下文想当然）；(e) 块整体缩进平移（humanize 把 8/12 空格写成 4/8，内容逐字正确）。解析器对策：SEARCH 侧容错阶梯「原样 → 剥行号前缀 → 剥行尾 `\n` → 剥一层引号转义」（累积）+ 恒定缩进平移命中（替换行同量回锚），每档由唯一落位校验把关；整块落不上时剪纯上下文救援（两侧相同的未命中行视为无编辑意图可剪，只留精确连续核心；两侧不一致的未命中行含编辑意图照旧拒绝；核心行歧义不许缩档）；**REPLACE 侧与 SEARCH 侧解耦独立择优**（SEARCH 在剥前缀档即命中时同变换救不了载荷转义——行 1 实测教训），按落地后整文件 `compile`（口径同 `edit_application`）在「原样 / 剥行尾 `\n` / 再剥引号转义」间取值，转换越少越优先。只编辑已展示行的纪律不变。
- 复判方法论与产物口径：伪影修复只改判定不改请求体，已完成生成命中缓存零成本复判；按「旧回执不删」留档 7 份产物——`edit-surface-1212-32b.json`（v0）、`-rerun.json`（仅剥前缀）、`-rerun2.json`（REPLACE 同变换，有缺陷）、`-rerun3.json`（未含行尾 `\n` 档）、`-rerun4.json`（未含剪上下文）、`-rerun5.json`（未含缩进平移）为过程口径，`-rerun6.json` 为权威产物。全量缓存响应伪影审计脚本一次性（实验目录 `probe_shown.py`，只读）确认五类伪影全部被阶梯覆盖。
- **结果解读（不声称提升）**：表示层可安全救回的已全部救回（sr 臂从 v0 的 `edited` 1/8 到 3/8，humanize 两行从「伪影拒」变「编辑落盘」），但 `pass` 恒 0 的原因随之显形为两类**非表示问题**：(a) **内容能力**——humanize 两行改错了位置（落在 261-263 的 `int(value)`，gold 在 285 区的 `rounded_value` 进位，测试仍挂 `test_intword_rounding_rollover`），marshmallow 用「4 行并 1 行」重构式改法（行数不等、无法在「只编辑展示行」纪律下安全融合，照旧拒）；(b) **结构性表面覆盖**——boltons noisy 与 tenacity 双行的目标行/插入锚点在展示面之外（oracle 4/8 上限的正确拒绝）。statement 臂 8/8 落盘但测试全不过（exit 1），与 1208-8b 口径一致。
- **A/B 对照结论**：在 gold 可表达的 4 行上（humanize ×2、marshmallow ×2），sr 与 statement 两臂 `pass` 仍 **0/4**，触发讨论稿决策点 3 的分支（C 迁移实验 / 按决策点 2 处理：收窄主张 / 放宽定位器 / 换题）——**待用户拍板，未代做**。讨论稿 4 个决策点全部仍开放。
- 文档同步：`docs/design/edit-surface-redesign-1212.md`（五类伪影、解析器阶梯与救援、7 份产物口径）、`docs/evaluation-runbook.md` 与 `benchmarks/coding/README.md`（容错阶梯、缩进平移、产物口径）已更新。
- 红线遵守：全部结果为新文件、历史产物并存未改写、未放宽门禁、未伪造数字、未 commit、未 push；2026-12-09 的 4 项拍板继续有效。
- 门禁（本次改动后）：`pytest tests -q --no-cov` 2391 passed，`ruff check src tests benchmarks` 干净，`mypy src` Success（246 个源文件）；测试文件拆分（`test_search_replace.py` 110 行 + `test_search_replace_recovery.py` 235 行，合计 24 项）后单独复验 24 passed、ruff 干净。

**续三十（2026-12-12）**

- 第 21 项（条件化冲突分支）模型半边收口——隐式条件语义抽取的离线可选路径落地（`src/dmsa/memory/coding/implicit_conditions.py`，即 OPEN_ISSUES 4.4 的「需语义抽取、破零依赖」部分）：`ImplicitConditionExtractor(complete)` 接受注入的文本补全函数（单提示词进、模型原文出，客户端由离线管线提供，注入式口径同 `ModelAssistedPolicyProposer` 先例），从验证消息自由文本抽环境/场景限定词（platform、runtime 版本、locale、tenant、region），输出与显式抽取同形的条件元组。模型输出确定性校验：剥围栏 → 剥 ``<think>`` 块 → 从首个 ``{`` 取第一个完整 JSON 对象的容错阶梯后，必须是 `{"conditions": {...}}`、键 `[a-z][a-z0-9_.-]{0,31}`、值不含空白/逗号/分号/等号、至多 4 对，不合抛 `CodingMemoryValidationError` 不静默修正内容（阶梯只做定位不做改写）；同一回答内同键异值视为歧义回退无条件（与显式口径一致）。融合语义 `event_conditions_with`：**显式键优先**，模型只补显式没有的键，确定性键不被模型改写。
- `rekey_conditions(db, user_id, extractor, patch_key=None)` 离线重算 `episode_versions.cond`：条件取自各卡验证证据所在消息（`evidence_fields → chunks → messages` 链路），按消息 ID 顺序先者优先融合，整体原子提交（任一条抽取失败全部回滚，不留半套条件键），只改条件键分组、不重放历史失效/取代判定（边界写入算法文档）；写入路径零依赖确定性不变，`event_conditions` 不改。测试 `tests/test_implicit_conditions.py` 8 项（抽取归一、畸形拒绝、字符集与上限、同键异值歧义、跨组先者优先、显式优先融合、rekey 落库幂等与 patch_key 过滤、冲突保显式、失败整体回滚）。
- 抽取质量探针（`benchmarks/implicit_conditions_probe.py` → `benchmarks/results/implicit-conditions-probe-1212*.json`）：合成夹具 N=8（含无条件与假设句负例），指标为融合条件键与金标的完全一致数，口径注明「合成夹具可行性探针、本地代理指标、非语料级准确率」。
- 探针结果（权威 `implicit-conditions-probe-1212{,-8b}-rerun.json`）：qwen3:32b **4/8**、qwen3:8b **6/8** 融合条件键与金标完全一致；v0 产物（无 `-rerun` 后缀，提示词允许 `{}` 而解析器拒绝的契约缺陷期，32B 3/8、8B 4/8）按「旧回执不删」保留，缺陷已修（解析器接受 `{}` 为无条件）并补契约测试。剩余失败模式两类：(a) **假设句误抽**——两档都把「猜测如果在 Windows 上可能会失败，未验证」抽成 `platform=windows`，提示词明示不抽推测句仍失守（模型能力限制）；(b) **键/值表述漂移**——`tenant_mode`/`tenant`、`mac_os`/`macos`、`single_tenant`/`single` 的同义漂移导致严格金标不中，语义部分等价但多出的键会造成条件键过分割风险。合成夹具 N=8 可行性口径，不声称语料级准确率；语料级准确率与检索侧按分支展示仍未做。
- 门禁（本次改动后）：`pytest tests -q --no-cov` 2400 passed，`ruff check src tests benchmarks` 干净，`mypy src` Success（247 个源文件）。
- 红线遵守：探针与实现均为新文件，v0 探针产物按旧回执保留未改写，未放宽门禁、未伪造数字、未 commit、未 push。

**续三一（2026-12-12）**

- 第 3 项解题器侧可行性审计（只读核对，未跑批、未产生新结果文件）：执行入口为 `benchmarks/coding/independent_trials.py`（冻结计划上 baseline vs dmsa 两臂、逐行落盘可续跑），lab = `F:\Jensen\code\agent-memory\.experiments\goal-independent`，计划 8 份齐备（`independent-plan.json`、`cattrs-plan.json` 与 `independent-plan-ext-1208-b1…b6.json`，合计 208 条计划行，去重口径 67 配对 / 134 条 × 2 臂 ≈ 268 次求解）。
- **硬阻塞 a（模型失配）**：全部计划冻结 `model` digest 为 `768323a7…`，当前 Ollama 已装 6 个模型无一匹配（`qwen3:32b=030ee887…`、`qwen3:14b=bdbd181c…`、`qwen3:8b=500a1f06…`、`qwen3:4b=359d7dd4…`、`dmsa-eval-qwen3:4b=cf3a8117…`、`nomic-embed-text=0a109f42…`）；`version()` 守卫必然报 `model differs from frozen cohort`，冻结计划在当前机器状态上不可执行。重跑二选一：以现行模型**重新冻结计划**（新计划文件、旧文件不动，但「以哪个模型档为确认集基准」属口径决定，待拍板）或恢复 12-08 时的旧模型 blob（不可得）。
- **硬阻塞 b（仓检出缺失）**：`lab/sources/` 仅存 cattrs、flask、flask-shallow、itsdangerous、markupsafe、werkzeug、werkzeug-shallow 7 仓；扩样 6 仓（boltons、humanize、tenacity、jmespath、cachetools、blinker）检出已不在盘上（`F:/Jensen` 5 层深度内未找到，结果与日志里也无路径留痕），需按计划内 `(repo, revision)` 重新克隆标定后才能跑。
- **规模**：268 次求解按 32B 量级估计 15 小时以上（逐行落盘可断点续跑，但需跨会话）。第 5 项第四臂 solver 侧同样挂在解题器配置（决定②已落实）之上，但其对照口径（等长对照 vs 全证据净增）在 `baseline_pass=0` 下仍不可测，同属讨论稿决策点 3 范围。
- 结论：第 3 项解题器侧的启动条件 = 用户对「确认集基准模型档 / 是否重新冻结计划」拍板 + 6 仓检出恢复（或授权重克隆）+ 跨会话跑批；在此之前无可自主推进的落盘工作。本轮仅新增本审计记录，红线遵守（未跑批、未改计划、未 commit、未 push）。
