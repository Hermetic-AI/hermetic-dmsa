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

---

## 6. 验收标准（Phase 1）

1. `benchmarks/vertical/backends/` 有 ≥3 个测试文件，覆盖正常/异常/边界三态。
2. 差旅数据集导入器可把 `real-seed-smoke-v0.1.0` 转成 vertical record，且
   **同 seed 两次运行逐字节一致**。
3. dmsa / mem0 两臂在 smoke 集上跑出配对结果，报告标注 `official_score: null`。
4. 不可比的指标在产物里是 `null` 且有原因字段，不出现 0 值伪装。
5. ruff / mypy 全过；无 >300 行的 `.py`；中文 docstring + 英文变量名。

---

## 7. 后续（Phase 2+）

- 接 Memobase（需先在本地验证其配置项与 LLM/Embedding 接入方式）。
- 扩到 `real-seed-pilot-v0.2.0` → `real-seed-strengthened-v0.4.0`，
  **先跑 pilot 估算单位成本**再决定是否扩到 1100 arcs。
- 正式选型报告：主数字来自开源集（LongMemEval/LoCoMo 等），
  差旅合成集只做机制诊断并标注"合成"。
