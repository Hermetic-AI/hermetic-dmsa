# 记忆评测：本地回归与结果复核

第一次验证可以用一对几乎一样的行程。把客户拜访改为培训，其他条件不变，检查返回的原文有没有保留“培训除外”。[反事实评测](../blog/innovations/06-eval.md)解释成对判分，[M5 研究进展](progress.md)提供已完成的独立复验结果。

## 两份记忆的协同贡献

在项目目录执行 `python -m benchmarks.pair_utility`。示例新建临时库，写入原通知、改期和邻近项目，按项目状态读取两份依据，用固定核对器检查日期和前提。结果只供本地诊断，`official_score` 为空。

有真实对照记录时，用 `python -m benchmarks.pair_utility train.jsonl --holdout holdout.jsonl`。每行对应同一任务、同一读者、相同预算的四次独立判分。重置环境，保持工具权限和打分方式不变。输入示例只演示格式。

```json
{"task":"t1","reader":"v1","a":"day","b":"rule","budget":128,"empty":false,"only_a":false,"only_b":false,"both":true}
```

四项分别代表空手、只用甲、只用乙、两者合用，必须是布尔值。每个读者、有序来源对和预算单独估计。组内重复任务、缺臂和训练与留出任务重叠均拒绝。来源标识应包含分区和版本。同一读者标识应绑定固定的模型、提示和评分方式。

交互均值按“合用 − 仅甲 − 仅乙 + 空手”计算。单条或空手成功但合用失败时标记 `review`。其他情况下至少三道不同题且至少两道仅合用才成功时标记 `candidate`，其余 `observe`。这是试验性筛选阈值，不是上线标准。留出组只给候选组合，未知或非候选退回无记忆。分别核对救回、带坏、相对空手净增及始终合用的表现。无自动上线或信任写回。

## 运行公开回归

进入项目目录，使用装好开发依赖的 Python 环境。下面只跑公开用例，不会启动正式提交或复用独立题。

```bash
python -m pytest -q --no-cov tests/test_joint_01_05.py tests/test_m4_02.py tests/test_m4_03.py tests/test_m4_04.py tests/test_m4_05.py
```

这组测试分别检查有时间限制的更正、一次补查、证据组合、原文定位和联合交付。`--no-cov` 只用于定向回归。完整项目的覆盖率验收仍使用项目默认命令。

## 运行本地代码检索对照

从仓库根目录使用合成的小样本，比较无记忆和稀疏检索。请为每轮输出设置不同的文件名，避免覆盖之前的结果。

```bash
python -m benchmarks.coding --manifest benchmarks/coding/fixtures/mini.json --arms no_memory sparse --seed 17 --output benchmarks/results/coding-memory-mini.json
```

[代码任务说明](../../benchmarks/coding/README.md)列出了隔离运行方式。带外部模型的实验可能产生费用。运行前确认材料可以发给供应商。也可以通过[控制台手册](../manual/library.md)了解运行、榜单和比较视图。

## 运行差旅数据集评测

差旅数据集用 `manifest.json` + `arcs.jsonl` 描述"一条用户旅程 + 若干探针"，
由 `--kind travel` 适配层转成统一的评测记录。适配层只读数据文件，金标只用于判分，
不进入被测系统。

```bash
.venv/Scripts/python.exe -m benchmarks.vertical.multi_cli \
  --kind travel \
  --dataset F:/path/to/real-seed-pilot-v0.2.0 \
  --arms no_memory sparse_evidence sparse_evidence_dated recency_evidence \
  --output benchmarks/results/vertical-travel-pilot.json \
  --dump-evidence benchmarks/results/vertical-travel-pilot-evidence.jsonl
```

- `--dataset` 传**数据集目录**（里面要有 `arcs.jsonl`），不是单个文件。
- 读取端走本地 Ollama 的原生 `/api/chat`，并已带 `think=false`；
  默认模型是 `dmsa-eval-qwen3:4b`，可用 `--model` 与 `--ollama-url` 改。
- 每次运行请用不同的 `--output` 文件名，历史结果不覆盖。
- `--dump-evidence` 会把每题每臂的证据原文落成 JSONL，用于人工复核。
- 断点续跑加 `--resume`，检查点与结果同名（`.checkpoint.jsonl`）。

产出多两行差旅域槽位级指标，判定对象是**槽位的当前有效值**：

| 指标 | 含义 |
|---|---|
| `travel_slot_hit_rate` | 应命中的槽位被召回的比例 |
| `travel_svr_rate` | 命中里出现应失效值（已被取代 / 已过期 / 已删除）的比例 |
| `travel_delete_not_applied_rate` | 已删除的偏好仍出现在命中里的比例 |
| `travel_adoption_rate` | 应采纳的当前值出现在答案里的比例 |
| `travel_ignored_rate` | 应忽略的值没有被当作现状使用的比例 |
| `travel_per_proxy_rate` | 记忆把偏好写成否定时的**词面代理**比例，不等于已验证的记反率 |
| `travel_exclusion_positive_mention_rate` | 排除类槽位的值被非否定语境提及的比例（诊断量，单次例外会合法提到） |

否定语境按**子句**判定：相邻分句的否定不会污染本句的值。
不可判定的指标记 `null`，不写成 0。

### 把 mem0 / memobase 放进同一张表

外部记忆后端可以直接作为臂参与同一轮评测：reader、提示格式、判分函数与差旅槽位
指标全部复用，唯一变量是"证据来自哪个记忆系统"。

```bash
.venv/Scripts/python.exe -m benchmarks.vertical.multi_cli \
  --kind travel \
  --dataset F:/path/to/real-seed-pilot-v0.2.0 \
  --arms no_memory sparse_evidence mem0 memobase \
  --output benchmarks/results/vertical-travel-3way.json
```

- `mem0` 走自托管 Mem0 的 `/memories` 与 `/search`；`memobase` 走 Memobase 的
  `/blobs/insert`、`/users/buffer/.../chat`、`/users/profile/...` 与
  `/users/event/search/...`。默认地址是本机容器（`127.0.0.1:18888` 与
  `127.0.0.1:8019`），可用 `--mem0-url` / `--memobase-url` 改。
- Memobase 需要令牌：从环境变量 `MEMOBASE_API_KEY` 读取（不落盘、不进 argv）。
  令牌缺失时该臂在报告里记 `skipped` 并写明原因，**不写 0**。
- 写入与检索都很贵：Memobase 单次写入可达上百秒。同一旅程（`arc_id`）的多个
  探针共享一次写入，但跨旅程不共享。
- 外部后端不返回会话级映射，`evidence_recall` 恒为 `null`，不伪造。
- 报告里的 `Skipped arms` 段会列出被跳过的臂与原因。

### 从控制台页面发起

控制台「发起评测」页多了一个 **差旅记忆评测（可对比 mem0 / memobase）** 模板，
表单字段：数据集目录、输出文件名、臂、top-k、题量上限。

- 启动控制台时用 `--dataset-root` 放行仓库外的数据集目录（可重复传），
  例如 `--dataset-root F:/path/to/fh-travel-memory-eval/private/datasets`。
- 目录里必须含 `arcs.jsonl`，否则拒绝启动。
- 模板不暴露模型、URL 与密钥参数：模型走本地 Ollama 默认值，后端地址走本机默认
  地址，令牌只从环境变量读。

```powershell
.venv/Scripts/python.exe -m dmsa.console.cli --database ~/.dmsa/coding-memory.sqlite \
  --repo-root . --allow-jobs --dataset-root F:/path/to/fh-travel-memory-eval/private/datasets
```

数据集形态与金标语义见[垂直领域评测设计](../../internal/research/designs/vertical-domain-memory-evaluation.md)，
槽位级判定实现见 `benchmarks/vertical/travel_metrics.py`。

## 复核一条结果

1. 固定输入、源码快照、模型配置、数据库版本和随机种子。比较两种策略时只改变约定的因素。
2. 先用手写的正确答案和错误答案检查评分规则。必要证据、允许缺省的背景和明确不能出现的内容分开记录。
3. 在隔离环境中运行。记录实际返回的原文、来源、条件、条数、拼接后的长度和耗时。使用真实任务时，另存实际执行过的测试结果。
4. 分开统计有依据却返回空、没有依据时正确留空、依据返回不全、整对通过。报告分母和失败例。缺少记录时标为无法判定。
5. 公开开发题可用于调试。独立题一经使用即成为已见题，后续验证另出新题。冻结题和评分器有错误也保留原始结果并附解释。

## 发布边界

本地报告标为 `official_score: null · 本地代理指标`。正式成绩只能来自授权平台。正式跑分前核对许可、题单、执行器、提交渠道、模型范围与数据流向。隔离每个实验分组，冻结策略，禁止利用答案调参或把任务结果写回对照库。

[方法卡](method-card.md) · [论文与代码](paper-mapping.md) · [检索策略](../algorithms/research.md)
