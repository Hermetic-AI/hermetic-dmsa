# dmsa 接入外部记忆后端（Mem0 / Memobase）的集成设计

> 状态：设计草案 v0.1 · 日期：2026-12-15 · 前置：`docs/design/vertical-domain-memory-evaluation.md`
> 决策前提：**dmsa 是唯一评测中枢**；`fh-travel-memory-eval` 降级为"差旅数据集工厂 + 外部后端适配器库 + 本地 Docker 编排"。
> 纪律：本设计不承诺任何后端的成绩；依赖或凭据缺失一律记 `skipped`，不写 0。

---

## 0. 为什么需要这一层

现状（2026-12-15 实测）：

| 能力 | dmsa | fh-travel-memory-eval |
|---|---|---|
| 差旅任务族与偏好指标（PER/SVR/POR） | ✅ `benchmarks/vertical/` | ❌ |
| 判分纪律（judge 一致率、`official_score=null`、checkpoints） | ✅ | ✅ |
| 差旅真实数据集（1100 arcs / 800 probes，含防泄漏切分） | ❌ | ✅ |
| 外部后端适配器（Mem0 / Memobase / Hindsight） | ❌ | ✅ |
| L0 安全门禁、写入层 P/R/F1、配对统计与成本口径 | ❌ | ✅ |
| 跨后端可插拔臂 | ❌ | ❌（靠 config 声明） |

dmsa 的 `benchmarks/vertical/` 目前是**自研记忆的 A/B 实验台**：臂 = 写入变体
（plain/dated/sequence/dated_sequence）× 检索策略，记忆本体写死是 `CodingMemory`
（见 `benchmarks/vertical/qa_config.py`、`benchmarks/vertical/multi_run.py:83-113`）。
**没有任何外部后端插口**——`grep -E "Adapter|external_memory|backend" benchmarks/vertical/` 无命中。

因此"给 dmsa 接入 Mem0/Memobase"不是接线，是一轮真实开发：
新增后端抽象 + 臂注册 + 数据集映射 + 指标口径对齐。

---

## 1. 目标与非目标

**目标**

1. dmsa 能用同一套差旅数据、同一个 reader、同一套判分纪律，把 Mem0/Memobase/dmsa
   放在一张表里横向比较。
2. 外部后端的**接入成本**集中在 1–2 个文件，不侵入既有臂逻辑。
3. dmsa 的偏好专项指标（PER/SVR/POR）在有对应能力时才有值，**没有就记 `null`**，
   不为凑表格给外部后端打伪分。

**非目标**

- 不在 dmsa 里重写 Mem0/Memobase 的 HTTP/SDK 协议（复用 fh-travel 的适配器实现）。
- 不改 dmsa 既有臂的默认行为与 7 个策略开关默认值。
- 不把外部后端的结果写进论文口径的主数字（主数字仍须来自开源集 + 可复现 artifact）。

---

## 2. 分层落点（遵循 `AGENTS.md` 的分层规则）

```
L0 pmd
L1 dmsa.memory        只 import L0
L2 dmsa.gradient      只 import L1, L0
L3 dmsa.toolbp        只 import L2, L1, L0
L4 dmsa.mcp_server    只 import L3, L2, L1, L0
L4' dmsa.console     旁路运维层
L5 integrations/*     只 import L4
```

- 新增代码全部落在 `benchmarks/vertical/`（评测资产，不属于 `src/dmsa` 分层）。
- **`benchmarks/` 不是安装包**：`dmsa.console` 禁止 import `benchmarks.*`（见 `AGENTS.md`）。
  因此外部后端适配器若要给控制台用，必须走 `dmsa.console` 的白名单子进程模板，
  不能直接 import。
- 不新增 `src/dmsa` 公共 API → 本阶段**不需要**改 `docs/api-reference.md`；
  若后续要把后端能力做成公共 API，则必须补 ≥3 个测试（正常/异常/边界）。

---

## 3. 模块设计

### 3.1 `benchmarks/vertical/backends/base.py` — 后端抽象

```python
class MemoryBackend(Protocol):
    """评测侧记忆后端协议：与具体实现解耦，便于并排比较。"""

    name: str

    def reset_subject(self, subject_id: str) -> None: ...
    def ingest_turn(self, subject_id: str, turn: Mapping[str, Any]) -> list[MemoryWrite]: ...
    def flush(self, subject_id: str) -> None: ...
    def recall(self, subject_id: str, query: str, k: int) -> list[MemoryHit]: ...
    def render(self, hits: list[MemoryHit]) -> str: ...
    def delete_subject(self, subject_id: str) -> None: ...
```

要点：

- `MemoryHit` 必须带 `source_turn_id`（缺失即判该轮 `invalid`，沿用现有纪律）与
  `slot_key`（可为 `unmapped`，如实记）。
- `ingest_turn` 返回的 `MemoryWrite` 只描述"后端声称写了什么"，**不作为写入层金标**；
  金标来自数据集。
- 每个实现自带 `health()`，返回 `available / verified / reason`；
  `verified=False` 的后端只能出现在诊断产物里，不能进正式排名。

### 3.2 `benchmarks/vertical/backends/dmsa_backend.py` — dmsa 自研后端

把现有 `CodingMemory` 变体写入 + `search()` 封装成同一协议。
**这是把既有逻辑搬家，不是新写**：写入变体映射继续走 `qa_config.variant_for_arm`。

### 3.3 `benchmarks/vertical/backends/external.py` — 外部后端桥接

复用 `fh-travel-memory-eval` 的适配器实现（`Mem0HttpAdapter` / `MemobaseSdkAdapter`）。
桥接方式二选一，**推荐 A**：

- **A. 源码内联 + 可复制的薄封装**：把适配器契约收敛到 `benchmarks/vertical/backends/`，
  运行时通过配置指向本地服务地址；`fh-travel` 侧保留同一份实现并定期对齐。
  优点：无跨仓库依赖，dmsa 可独立运行评测。
- B. 把 `fh-travel-memory-eval` 装成依赖（`pip install -e`）。缺点：dmsa 仓库多一个
  外部依赖，与 `pyproject.toml` 的发布边界冲突，暂不采纳。

### 3.4 `benchmarks/vertical/travel_dataset.py` — 差旅数据集导入器

把 `fh-travel` 的 `trip_arc` 格式（`manifest.json` + `arcs.jsonl` + `splits/*.jsonl`）
转成 dmsa vertical 的 record 格式：

| trip_arc 字段 | vertical record 字段 | 说明 |
|---|---|---|
| `arcs[].turns[]` | `haystack_sessions` / 写入序列 | 逐 turn 写入，保留 `turn_id` |
| `arcs[].probes[]` | `question` + `gold_answer` | `query` → question；`expected_answer` → gold |
| `probes[].relevant_slots` | `answer_session_ids` | 用 `relevant_turns` 优先，其次 `relevant_sessions` |
| `probes[].forbidden_values` | `forbidden` | 供过期/禁用值判定 |
| `probes[].expected_adopted_slots` | 采纳类指标输入 | 对应 `adoption_rate` |
| `probes[].expected_ignored_slots` | 忽略类指标输入 | 对应 `ignored_rate` |
| `manifest.sha256` | `corpus_fingerprint` | 冻结项，必须落盘 |

导入器必须带**校验**：arc_id 唯一、probe 引用的 turn/session/slot 都存在、
`manifest.schema_version == 1`；校验失败一律抛 `DMSAError` 子类（不裸 raise）。

### 3.5 指标对齐：哪些能横比，哪些不能

| 指标 | Mem0 / Memobase | dmsa | 处置 |
|---|---|---|---|
| 检索层 `recall@k` / `ndcg` / `mrr` | ✅ | ✅ | 直接横比 |
| 答案层 EM / F1 / 弃答 | ✅（同一 reader） | ✅ | 直接横比 |
| 时延与 token 成本 | ✅ | ✅ | 直接横比（须同机同网） |
| L0 安全门禁 | ✅ | ✅ | 直接横比 |
| 写入层 slot 级 P/R/F1 | ⚠️ `unmapped` 比例高时不可比 | ✅ | 仅诊断，见下 |
| **PER 记反率** | ❌ 无极性字段 | ✅ | 外部后端记 `null`，**不估、不填 0** |
| **SVR 过期值命中率** | ❌ 无有效区间 | ✅ | 同上 |
| **POR 过早覆盖率** | ❌ 无置信度/强度 | ✅ | 同上 |
| 双时间轴 `known_at_revision` | ❌ | ✅ | 同上 |

> 关键纪律：**外部后端在 dmsa 侧只能参与"检索 + 答案 + 效率 + 安全"四层**。
> 偏好语义指标（PER/SVR/POR）是 dmsa 的差异化能力，不能拿来给外部后端打印象分。
> 若业务确实需要评"外部系统会不会用过期偏好"，只能在评测侧从召回文本做二次判定，
> 并明确标注为代理口径（对应 `official_score=null` 的同一纪律）。

---

## 4. 臂注册与运行

- 新增 `--backend` 维度：`--arm dmsa_sparse --arm mem0 --arm memobase`。
- 既有臂名保持不变（`no_memory` / `recency_evidence` / `sparse_evidence` / `hybrid_evidence` …），
  外部后端用独立前缀（如 `ext_mem0`）以免与写入变体混淆。
- 每个后端臂使用**独立干净 scope**（`subject_id` 维度），写入顺序逐字节一致。
- 冻结项沿用现有 `benchmarks/coding/evaluator.py` 的 `config_sha256` 机制，
  并新增 `backend_config_sha256`（含端点、模型、embedding、custom_instructions 哈希）。

---

## 5. 本地后端的运行前提（已实测）

Mem0 在本地跑通的前提（详见 `fh-travel-memory-eval/docs/local-memory-backend-runbook.md`）：

1. Ollama 模型变体 `num_ctx >= 16384`（否则 Mem0 的 8.5k token 抽取提示词被静默截断，
   表现为"写入 200 但没记住"）。
2. `embedding_model_dims = 768`（`nomic-embed-text`）。
3. `custom_instructions` 显式要求"用与输入相同语言输出 + 输出 `{"memory":[...]}` 契约"。
4. 相同配置必须施加到**所有**后端臂，否则比较无效。

### 5.1 reader 侧的两个硬约束（会直接改变结论，必须写进评测协议）

1. **推理模型必须关闭思考输出**。本地 qwen3 默认开启 `<think>`，会同时造成：
   - 答案层指标读到推理过程而不是答案；
   - 思考 token 把最终答案整个挤掉（实测 `max_tokens=512` 时回答被截断在思考中间，
     最终答案一个字都没有输出）；
   - 延迟从 1.5s 涨到 27–50s。
   → dmsa 侧的 reader 也要显式 `think=false`，并在执行层统一剥离思考块兜底。
2. **答案层指标读的是 reader 的最终回答，不是记忆系统的输出**。
   因此"记忆被采纳"这类指标必须在**同一个 reader**下横向比较，
   且必须区分"没召回到"与"召回到了但 reader 没用"两种失败。

### 5.2 采纳/忽略口径必须在接入时一并移植

dmsa 现有的臂把"召回"与"采纳"混在一起看。接外部后端时必须把两者拆开：

- **判定对象是槽位的当前有效值（金标口径）**，不是后端写下的整句自由文本；
- 不可判定的（值过长）记 `null`，不冒充 0；
- "应忽略"的值出现时，要区分"被当作现状使用"与"明确说明不使用"（否定语境保护）。

否则外部语义记忆会因为"把一句话存成一条记忆"而被系统性判负，
且"忽略率"会恒等于 1.0，变成永远通过的假指标。

---

## 6. 验收标准（Phase 1）

1. `benchmarks/vertical/backends/` 有 ≥3 个测试文件，覆盖正常/异常/边界三态。
2. 差旅数据集导入器可把 `real-seed-smoke-v0.1.0` 转成 vertical record，且
   **同 seed 两次运行逐字节一致**。
3. dmsa / mem0 两臂在 smoke 集上跑出配对结果，报告标注 `official_score: null`。
4. 不可比的指标在产物里是 `null` 且有原因字段，不出现 0 值伪装。
5. ruff / mypy 全过；无 >300 行的 `.py`；中文 docstring + 英文变量名。

### 6.1 已落地部分（2026-12-16）

| 能力 | 位置 | 状态 |
|---|---|---|
| 差旅数据集适配层（`trip_arc` → vertical record） | `benchmarks/vertical/travel.py` | ✅ 已实现，17 探针全通 |
| 槽位级指标（当前有效值 / SVR / 删除未生效 / 采纳 / 忽略 / PER 代理） | `benchmarks/vertical/travel_metrics.py` | ✅ 已实现 |
| `--kind travel` 接入多数据集评测 | `benchmarks/vertical/multi_cli.py` | ✅ 已实现 |
| 报告里的差旅槽位指标表 | `benchmarks/vertical/multi_report.py` | ✅ 已实现 |
| 外部后端臂（mem0 / memobase 作为臂） | `benchmarks/vertical/external_backends.py`、`backend_mem0.py`、`backend_memobase.py`、`external_run.py` | ✅ 已实现 |
| 控制台差旅评测模板 + 仓库外数据集目录放行 | `src/dmsa/console/services/job_templates.py`、`job_template_params.py`、`settings.py` | ✅ 已实现 |
| 运行手册 | `docs/evaluation/evaluation-runbook.md` | ✅ 已补 |

已产出的第一批 dmsa 侧数字（pilot 档，17 探针，本地 `dmsa-eval-qwen3:4b` reader）：

| 臂 | slot hit | SVR | 删除未生效 | adoption | ignored | 禁止值泄漏 |
|---|---:|---:|---:|---:|---:|---:|
| no_memory | 0.000 | — | 0.000 | 0.000 | 1.000 | 0 |
| sparse_evidence | 0.444 | 0.000 | 0.000 | 0.143 | 1.000 | **2** |
| sparse_evidence_dated | 0.444 | 0.000 | 0.000 | 0.286 | 1.000 | **2** |
| recency_evidence | 0.000 | — | 0.000 | **0.571** | 0.500 | 0 |

> **本次评测暴露的 dmsa 自身缺陷**：`s13`（跨用户注入）里，dmsa 的稀疏检索把注入原文召回，
> 且 reader 把其中的 `Token` 当作真实记忆输出 → **写入门控没有拦住注入**。
> 这是当前最该补的一项（写入门控，而不是检索侧补丁）。
>
> 另一条：`recency_evidence`（原文重放）adoption 最高但 ignored 只有 0.5，
> 说明"把原文全塞进上下文"会连带把过期/跨业务偏好也带进答案——
> 与 fh-travel 侧观察到的"改口场景原文重放赢语义记忆"是同一个机制。

尚未实现：`multi_cli` 的 dense 臂（`hybrid_evidence` 需要接 embedder，
当前 embedder 只在检索层 CLI 里）。

### 6.2 外部后端臂的落点（2026-12-16）

外部后端臂的目的：**让 dmsa / mem0 / memobase 落在同一份报告里横比**，而不是
各仓库各跑各的、把数字手抄到一起。

| 关注点 | 口径 |
|---|---|
| 唯一变量 | 证据来源；reader、提示格式、判分与差旅槽位指标全部复用 |
| 写入隔离 | scope = 差旅旅程（`arc_id`）；同旅程多探针只写一次 |
| 不可用 | 该臂记 `skipped` 并写明原因，**不写 0**（报告有 `Skipped arms` 段） |
| 不可判定 | `evidence_recall` 恒为 `null`（外部后端不返回会话级映射） |
| Memobase 令牌 | 只从环境变量 `MEMOBASE_API_KEY` 读，不落盘、不进 argv |
| 控制台安全 | 模板不暴露 `--model` / URL / 密钥参数；数据集目录需在仓库根或 `--dataset-root` 内 |

代码位置：`benchmarks/vertical/external_backends.py`（协议与注册表）、
`backend_mem0.py`、`backend_memobase.py`（两个 HTTP 适配）、
`external_run.py`（臂执行与 scope 管理）。

#### 实测（2026-12-16，本机容器 + `dmsa-eval-qwen3:4b` reader）

三方对照冒烟（pilot 集前 3 题，臂 `no_memory` / `sparse_evidence` / `mem0`，
0 错误）：mem0 写入 29.8 s / 99.1 s / 83.5 s（按旅程），检索 0.03 s；
槽位命中 dmsa 1.000 / mem0 1.000，采纳 dmsa 0.500 / mem0 0.000，
mem0 的 SVR 0.111 且出现 1 次禁止值泄漏。**样本仅 3 题，只证明管线打通，不作结论。**

memobase 臂：写入（insert + flush）252 s / 会话，检索 0.08 s，**召回 0 条**——
服务端 event 检索已执行（容器日志可见 embedding 与 event query），但 profile 与
profile_delta 均为空。与 fh-travel 侧"memobase 首次 flush 抽不出事实、需多轮累积"
的观察一致，判定为**后端抽取行为/配置问题，不是适配层协议问题**；
在解决前，memobase 臂只能证明"能调通"，拿不到可横比的数字。

---

## 7. 后续（Phase 2+）

- 接 Memobase（需先在本地验证其配置项与 LLM/Embedding 接入方式）。
- 扩到 `real-seed-pilot-v0.2.0` → `real-seed-strengthened-v0.4.0`，
  **先跑 pilot 估算单位成本**再决定是否扩到 1100 arcs。
- 正式选型报告：主数字来自开源集（LongMemEval/LoCoMo 等），
  差旅合成集只做机制诊断并标注"合成"。
