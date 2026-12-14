# Agent Memory 评测数据集全景清单（2026-12 检索版）

> 检索范围：GitHub / Hugging Face / arXiv / 公开榜单，截至 2026-12-05。
> 目的：为 `hermetic-dmsa` 选外部数据集做效度验证，区分「真·记忆基准」「长上下文基准」「Agent 环境基准」三类。
> 标注约定：**HF ID 已核实**（来自数据集页或仓库 README）；⚠ 表示仅有 GitHub/论文入口或 ID 需自行核对镜像。

---

## 0. 先立三条口径，否则数字不可比

1. **「记忆」≠「长上下文」**。LongBench / ∞Bench / RULER / NIAH 是把整段文本一次喂进去再提问，测的是注意力覆盖；记忆基准测的是**增量写入 → 压缩 → 检索 → 更新/遗忘**的闭环。前者只能当**地板对照**，不能当记忆成绩。
2. **「仓库级检索」≠「跨任务经验复用」**。SWE-bench 系列测的是单任务内找代码；VibeMemBench / SWE-ContextBench / MemDev-Bench 才把「历史任务是否帮到当前任务」隔离开来。
3. **judge 口径决定分数**。LongMemEval 官方是 gpt-4o + 分题型 prompt；LoCoMo 常用 binary CORRECT/WRONG 且是否计入 adversarial（Cat5）各家不一。跨论文抄数字基本都会错 5–20 分。

---

## 1. 文本 / 对话长期记忆（核心赛道）

### 1.1 必跑四件套

| 基准 | 形态与规模 | 测什么 | 入口 |
|---|---|---|---|
| **LoCoMo** (ACL 2024) | 多人多会话对话；公开评测常用 `locomo10`（论文 50 段）；约 1,540 道非对抗 QA + 对抗集；平均 ~600 turns / 16K tokens | 单跳、多跳、时序、开放域、对抗；事件摘要 | GitHub `snap-research/locomo`（无官方 HF，社区镜像多） |
| **LongMemEval** (ICLR 2025) | 500 题；S≈115K tokens / ~40 会话；M≈500 会话 / 1.5M tokens | 信息抽取、多会话推理、时序、知识更新、拒答、单会话偏好 | **HF `xiaowu0162/longmemeval-cleaned`**；GitHub `xiaowu0162/LongMemEval` |
| **MemoryAgentBench** (ICLR 2026) | 增量多轮交互，100K+ tokens；重构 + EventQA + FactConsolidation | 四维解耦：精确检索 AR / 测试时学习 TTL / 长程理解 LRU / 选择性遗忘 | **HF `ai-hyz/MemoryAgentBench`**；GitHub `HUST-AI-HYZ/MemoryAgentBench` |
| **BEAM** (ICLR 2026) | 100 段对话 / 2,000 题；128K · 500K · 1M · 10M 四档；含 coding / math / general 域 | 10 项能力：事实抽取、更新、矛盾消解、时序、指令/偏好、多跳、摘要、拒答 | **HF `Mohammadta/BEAM`、`Mohammadta/BEAM-10M`**；GitHub `mohammadtavakoli78/BEAM` |

> 提示：LongMemEval 的 S/M 分 split 分数**不可互换**；BEAM 的 HF `100K` split 对应论文的 `128K`。

### 1.2 记忆机制 / 幻觉 / 遗忘（诊断用，不是刷分用）

| 基准 | 特点 | 入口 |
|---|---|---|
| **MemBench** (ACL Findings 2025) | 参与 / 观察两类场景，事实记忆 + 反思记忆；同时报准确率、召回率、容量、时间效率 | GitHub `import-myself/Membench`；⚠ 勿与 **HF `mteb/MemBench`** 混淆（后者是检索基准，同名不同物） |
| **HaluMem** | 首个**操作级**记忆幻觉基准，拆成抽取 / 更新 / 问答三阶段归因 | arXiv 2511.03506 |
| **Memora** (ACL 2026) | 同时给「该记住」和「该遗忘（已删除/已更新）」打分，合成 FAMA 指标；10 persona × weekly/monthly/quarterly | GitHub `wangzhiran2015/Memora` |
| **Minerva** | 可编程记忆测试，自由组合考察项 | GitHub（Minerva 项目页） |
| **MemoryBench**（清华） | 记忆 + 持续学习，on-policy / off-policy 交互模拟 | arXiv 2510.17281 |
| **Evo-Memory** | 测试时自演化记忆（test-time learning） | 见 Awesome-Agent-Memory 索引 |

### 1.3 超长 / 多源 / 轨迹型（2026 新一批）

| 基准 | 形态 | 入口 |
|---|---|---|
| **RHELM**（Microsoft） | 真实异构演化长期记忆：10 组人设 / 1,305 QA / 629 会话 / 625 邮件线程 / 1,053 附件 | HyperAI 在线；论文《Beyond Static Dialogues》 |
| **LifeBench** | 每人一年、多源数字痕迹（手机/健康/照片）；10 用户 / 2,003 题 / ~66M tokens；含非陈述性推理 | GitHub `1754955896/LifeBench` |
| **Memoria-Bench** (ICML 2026) | 完整时序 agent 轨迹，跨深度研究 / 代码 / 科学与开发 7 个域；百万 token | GitHub `zjxx/Memoria` |
| **AMA-Bench** | 长程 agent 轨迹（状态/动作/观测/工具输出）的保留与长时程记忆 | arXiv 2602.22769 |
| **MemoryArena** (ICML 2026) | 多会话 Memory-Agent-Environment 闭环，子任务显式互相依赖（网页导航/偏好规划/渐进搜索/形式推理） | arXiv 2602.16313 |
| **LongMemEval-V2** | web agent 环境经验：静态/动态状态、工作流、坑点、前提感知；历史轨迹最长 115M tokens | arXiv 2605.12493 |
| **EverMemBench** | 多方职场对话，细粒度召回 / 记忆意识 / 用户画像 | arXiv 2602.01313 |
| **Mem2ActBench** | agent 能否**主动**用长期记忆驱动工具选择与参数落地（非被动问答） | ACL 2026 |
| **Mem-Gallery** 之外的 **ES-MemEval / EvoEmo** | 情绪与情景记忆的多模态扩展 | arXiv 2602.01885 |

### 1.4 个性化 / 用户画像（记忆的「软」指标）

| 基准 | 形态 | 入口 |
|---|---|---|
| **PersonaMem v1** | 180+ persona，≤60 会话，~1M tokens，15 场景 | **HF `bowen-upenn/PersonaMem-v1`** |
| **PersonaMem v2** | 1,000 persona / 26,100 偏好 / 5,000 QA；含**多模态 split**；支持偏好随时间更新 | **HF `bowen-upenn/PersonaMem-v2`** |
| **PersonaMem v3** | 社交信息流式消费轨迹（222K 事件），偏好从行为中隐式推断 | **HF `bowen-upenn/PersonaMem-v3`** |
| **LaMP** | 个性化检索/分类/生成七任务（非长对话，但常作偏好记忆对照） | GitHub `LaMP-Benchmark/LaMP`；⚠ ID 待核 |
| **PRISM / PrefEval** | 真实用户偏好对齐 / 长对话多步推理 | 论文 |

### 1.5 经典历史基线（审稿人一定会问）

- **MemoryBank + SiliconFriend**（艾宾浩斯遗忘曲线，2023）：carecall 中文心理咨询对话，仍是遗忘机制的标准对照。
- **MSC / Multi-Session Chat**（ParlAI）：跨会话一致性的元老数据集。
- **DuLeMon**：长期对话中的事件总结与回忆。
- **Conversation Chronicles**：rejection / recall 两类长期记忆任务。
- **MOOM**：超长角色扮演对话的记忆维护/组织/优化（中文，ZH-4O）。

---

## 2. 代码域（Coding Agent Memory）

**关键区分**：仓库级上下文（RepoQA 等）只测「能不能在长代码里找到东西」；跨任务记忆要测「上次修的 bug 对这次有没有用」。

| 基准 | 形态与规模 | 评测方式 | 入口 |
|---|---|---|---|
| **VibeMemBench** | 90 个仓库 / 9 语言 / **111 个编码目标** + **3,634 条历史轨迹**（2.2 GB）；目标含 bug fix、feature、接口变更、配置 | 同一 agent/工具/沙箱/预算，只改记忆条件；**可执行测试**判定是否解决；history 有 causal rule 防未来泄漏 | **HF `Tongyi-ConvAI/VibeMemBench`**；GitHub `AlibabaResearch/DAMO-ConvAI/tree/main/VibeMemBench` |
| **SWE-ContextBench** | 基于 SWE-bench Lite / Multilingual / Verified；1,007 基础任务 + 362 相关任务；53 仓库 / 9 语言 | 预测准确性 + 时间效率 + token 成本三轴；oracle 与自主检索两种设置 | GitHub `jiayuanz3/SWEContextBench`；数据在 HF（⚠ ID 待核） |
| **MemDev-Bench** | 22 仓库 / 4 语言 / 555 基础任务 + 4,869 历史任务；历史按 **强相关 / 弱相关 / 无关** 标注 | 三个场景：related / noisy / repo-history；solve rate 二分判定；报告 rescue 与 harm 配对 | arXiv 2610.27524（⚠ 开源状态待确认） |
| **SWE-bench** | 2,294 实例（12 个 Python 仓库）；Lite 534；Verified 500；Multilingual 300/42 仓库；Multimodal 含截图与 UI | 单元测试 FAIL_TO_PASS / PASS_TO_PASS | **HF `princeton-nlp/SWE-bench`、`princeton-nlp/SWE-bench_Verified`**、`SWE-bench/SWE-bench_Multimodal` |
| **RepoQA** | 长上下文仓库级代码检索（多语言） | 检索命中 | GitHub `eval-sys/RepoQA`（⚠） |
| **Long Code Arena** | 6 个仓库级任务（补全/生成/修复等） | 任务专属指标 | HF `JetBrains-Research/lca-*`（⚠ 多个子集） |
| **CrossCodeEval / RepoBench / Commit0** | 跨文件补全 / 仓库补全 / 从零实现库 | EM、pass@k、测试 | GitHub / HF（⚠） |

**读法**：如果只想证明「记忆层有用」，用 VibeMemBench 的对照协议（同 agent 只改记忆条件）是最干净的；SWE-bench 只能证明「agent 会改代码」。

---

## 3. 多模态（图 / 音 / 视频 / 具身）

| 基准 | 形态与规模 | 入口 |
|---|---|---|
| **Mem-Gallery** (2026) | 20 场景 / 3,962 轮 / 1,490 图 / 平均 12 sessions；多会话图文对话 + 评估 QA | **HF `Ethan-Bei/Mem-Gallery`**；GitHub `Yanjun-Zhao/Mem-Gallery`；基于 MemEngine |
| **MemLens** (NeurIPS 2026 D&B) | 789 题 × 4 长度档（32K/64K/128K/256K）；5 能力（抽取/多会话推理/时序/知识更新/拒答）；80.4% 题必须看图，抽掉证据图后前沿 VLM 掉到 <2% | **HF `xiyuRenBill/MEMLENS`**；GitHub `xrenaf/MEMLENS` |
| **VoxMem** (2026) | 3,196 样本 / 34,743 段语音会话 / 177 小时；4 类声学证据（语义/说话人/副语言/环境声）× 4 类操作；8K–64K 预算 | **HF `AudioMemory/voxmembench`**；GitHub `swagshaw/voxmem` |
| **RoboMemArena** (2026) | 26 长时程任务 / 151 子任务 / 2,600 专家轨迹；68.9% 子任务依赖记忆；含真机评测与 leaderboard | **HF `RoboMemArenaBenchmark/RoboMemArena`**；GitHub `OpenHelix-Team/RoboMemArena` |
| **Persona-MME** | 长期个性化多模态理解 | 见 Awesome-Agent-Memory |
| **MBench** | 视频世界模型的记忆一致性 | 见 Awesome-Agent-Memory |

**长视频「地板」集**（不是记忆基准，但多模态记忆实验几乎都拿它们做对照）：
LVBench、Video-MME、LongVideoBench、MLVU、EgoSchema、CinePile、MovieChat+、TeleEgo（第一视角助手）、EgoLife。
多模态检索针：**MM-NIAH**。

---

## 4. 垂直领域

| 领域 | 数据集 | 规模与特点 | 入口 |
|---|---|---|---|
| **法律** | **Calderwood & Harkness**（Harvey LAB × Engram） | 46 客户 / 266 matter / 9,288 文件 / **108M tokens** / 250 任务；持久语料，同一批档案被问 250 次，考「先读成索引再复用」；MIT | GitHub `harveyai/harvey-labs/tree/main/tasks/firm-knowledge`；配套轨迹 **HF `violetxi/ch-trajectory-pool-qwen3.5-4b`** |
| **医疗** | **MedMemoryBench** | ~2,000 sessions / 16,000 turns；**evaluate-while-constructing 流式评测**；提出「记忆饱和」现象（持续写入反而降低检索鲁棒性） | GitHub `AQ-MedAI/MedMemoryBench`；arXiv 2605.11814 |
| **金融/咨询/法律** | **APEX-Agents**（Mercor） | 480 任务 / 33 worlds / 平均每 world 166 文件；9 个应用 63 个工具；专家 rubric 二值判分 | **HF `mercor/apex-agents`**（CC-BY 4.0，**禁止训练**） |
| **客服/企业流程** | **τ-bench / τ² / τ³** | retail / airline / telecom / banking；pass^k 可靠性指标；τ³ 加语音与 ~700 文档知识库 | `taubench.com`；GitHub `sierra-research/tau-bench` |
| **工具调用** | **BFCL v4** | 单轮/多轮/并行/不可答；v4 新增 agentic web search 与 **memory** 子项 | GitHub `ShishirPatil/gorilla`（bfcl） |
| **企业后台** | **WorkArena / WorkArena++** | ServiceNow 任务，682 题 | GitHub `ServiceNow/WorkArena`（⚠） |
| **MCP / 多工具** | **MCP-Atlas**、**ToolSandbox**（Apple）、**VitaBench**、**ACEBench** | 有状态工具、隐式状态依赖、干扰工具、信息不足时拒答 | ToolSandbox: GitHub `apple/ToolSandbox` |
| **中文** | **memory-eval-zh** | LongMemEval-S 中文版 470 题（剔除 30 题敏感）+ LoCoMo 中文版（10 段/1,986 QA），逐字段对齐 | **HF `justis-xu/memory-eval-zh`** |
| **中文医疗** | **touchstone-longmemeval** | 100 题 / 6 维，中文健康对话记忆 | GitHub `qishengdong/touchstone-longmemeval` |

> 中文生态现状：**几乎全是翻译版或小型垂类集**。要做中文记忆评测，要么自己造，要么用翻译版 + 明确声明「非原生」。

---

## 5. 通用 Agent 环境（记忆只是其中一个变量）

这些不适合直接当「记忆分数」，但适合做**端到端效度**：记忆变好了，任务成功率是否真的上升。

| 环境 | 用途 | 入口 |
|---|---|---|
| **AgentBench** | 8 个交互环境，多环境通用能力初筛 | GitHub `THUDM/AgentBench` |
| **GAIA** | 466 道真实助理多步题，含多模态与网页操作；gated | **HF `gaia-benchmark/GAIA`** |
| **WebArena / VisualWebArena** | 812 个自托管网站长任务；AWM、ExpeL 都在此验证工作流记忆 | GitHub `web-arena-x/webarena` |
| **OSWorld** | 369 个跨应用桌面任务 | GitHub `xlang-ai/OSWorld` |
| **ALFWorld / WebShop / TextWorld / ScienceWorld** | ExpeL 的经验复用实验场地 | 各自 GitHub |
| **AppWorld / Gaia2** | 可交互应用世界 / 大规模 agent 环境 | 见 Awesome-Agent-Memory |
| **MineDojo / Voyager** | 具身+开放世界中的技能记忆 | GitHub `MineDojo/Voyager` |

---

## 6. 长上下文地板基线（必须报，否则会被质疑「记忆没做事」）

| 基准 | 规模 | 入口 |
|---|---|---|
| **LongBench v2** | 503 道多选，8K–2M words，六类任务（含长对话历史、代码库理解） | **HF `THUDM/LongBench-v2`** |
| **∞Bench (InfiniteBench)** | >100K，含 10 万级长文/长对话任务 | **HF `xinrongzhang2022/InfiniteBench`** |
| **BABILong** | bAbI 事实 + PG19 背景，4K–1M+，测分布式事实推理 | **HF `booydar/babilong`** |
| **RULER** | 多长度合成检索/追踪，事实上的长上下文标尺 | GitHub `NVIDIA/RULER` |
| **HELMET** | 多任务长上下文评测套件 | HF `princeton-nlp/HELMET`（⚠） |
| **NoLiMa / LV-Eval / NIAH** | 非字面匹配检索 / 中文长上下文 / 针堆 | GitHub |

---

## 7. 平台与工具链（比自己拼脚本省一个月）

| 平台/工具 | 价值 | 入口 |
|---|---|---|
| **Agent Memory Leaderboard (AML)** | 目前最权威的公开榜；**文本 / 代码 / 多模态三赛道**；参赛方只暴露 **Add / Search API**，平台统一 Answer+Eval；公开数据预检 + 私有数据防过拟合；Cycle 2 已超 300 队 | `agentmemoryleaderboard.ai`；GitHub `AML-memory/agent-memory-leaderboard` |
| **mem0 `memory-benchmarks`** | 官方三阶段流水线（Ingest → Search → Evaluate），统一跑 LongMemEval / LoCoMo / BEAM | GitHub `mem0ai/memory-benchmarks` |
| **Memory & Context Eval Harness** | 可插拔 provider（Mem0/Zep/Supermemory/自研），含 dashboard、DEVIATIONS.md 记录口径偏差 | GitHub `maximem-ai/memory_and_context_eval_harness` |
| **OmniMemEval** | BEAM 全量转换脚本 + nugget 判分 + 分档报告 | GitHub `MemTensor/OmniMemEval` |
| **MemEngine** | 统一实现 10+ 记忆系统，Mem-Gallery 的 baseline 底座 | GitHub `BaiL-Lab/MemEngine` |
| **Awesome 索引** | 基准/系统/论文全景 | `TeleAI-UAGI/Awesome-Agent-Memory`、`XiaomingX/awesome-ai-memory`、`Snseam/awesome-agent-memory` |

---

## 8. 针对 `hermetic-dmsa` 的三档组合

**A. 地板档（半天，先确认不是长上下文在冒充记忆）**
`LongMemEval-S`（470 可答 / 500 全量两套都报）+ `LoCoMo`（声明是否计 Cat5）+ `LongBench v2`（上限对照）。
成本：LongMemEval-S 全量 ingest 约 24,000 sessions / 246,750 turns，单机跑一轮是「小时级到天级」，务必先 `--max-questions 3` 冒烟。

**B. 标准档（1–2 周，能对外说话）**
A + `MemoryAgentBench`（四维解耦，能定位是检索弱还是写入丢信息）+ `BEAM 100K/1M`（规模退化曲线）+ `Memora` 或 `HaluMem`（遗忘/幻觉，这两个最容易被问）。
报告结构建议：能力分项 + 规模曲线 + token/延迟三件套（AML 就是按这三轴排的）。

**C. 生产档（1 个月，领域效度）**
B + 领域套件：
- 代码 → `VibeMemBench`（协议最干净）+ `SWE-ContextBench`（自带 oracle/自主检索两档）
- 多模态 → `Mem-Gallery`（对话型）+ `MemLens`（长度分档，成本最高）
- 医疗 → `MedMemoryBench`（流式评测，贴近线上）
- 法律/知识密集 → `C&H`（108M tokens，一次性读懂成本能摊到 250 题上）
最后提交 AML 代码赛道做第三方复核。

> 你已有的 AML 代码赛道成绩（综合 56% / 缺陷 51.52% / Noisy 54%）属于**单点、非官方可复现**，配合 VibeMemBench 的配对协议可以把「记忆到底带来多少可执行收益」说清楚。

---

## 9. 八个坑（踩过的都在这里）

1. **同名不同物**：`mteb/MemBench`（检索）≠ agent MemBench；`MemoryBench` 至少有三个不同工作。
2. **judge 不可比**：LoCoMo 的 91 分和 LongMemEval 的 94 分不是同一把尺；换 judge 前先固定 prompt 与模型版本。
3. **版本漂移**：LoCoMo 50 段 → 公开评测 10 段；LongMemEval 500 题 vs 470 可答；BEAM HF 的 `100K` 就是论文 `128K`；`memory-eval-zh` 剔了 30 题敏感。
4. **合成数据占比高**：BEAM、RHELM、LifeBench、PersonaMem、MemBench 全是合成；真数据只有 SWE-bench 系、C&H、APEX、AML 私有集。
5. **成本非线性**：BEAM-10M 单文件 ~1 GB；C&H 108M tokens 全量读一遍就是一笔钱；APEX 每 world 166 文件 + 63 工具。
6. **时间泄漏**：SWE-bench 类必须按 `created_at` 切分；VibeMemBench 用 causal rule 保证 target 看不到自己的未来。
7. **许可证**：BEAM 是 CC-BY-SA 4.0（传染）；GAIA 是 gated 且禁止转发；APEX 明确**禁止训练/微调**；C&H 是 MIT 可商用。
8. **中文空白**：除 `memory-eval-zh` 与 `touchstone-longmemeval`，几乎没有原生中文记忆基准；线上中文业务建议自建小集（200–500 题）做回归。

---

## 10. 可直接复制的加载片段

```python
# LongMemEval-S（清洗版）
from datasets import load_dataset
lme = load_dataset("xiaowu0162/longmemeval-cleaned")

# MemoryAgentBench（四维能力）
mab = load_dataset("ai-hyz/MemoryAgentBench")

# BEAM 1M / 10M
beam = load_dataset("Mohammadta/BEAM", "1M")
beam10m = load_dataset("Mohammadta/BEAM-10M")

# PersonaMem v2（含 multimodal split）
pm = load_dataset("bowen-upenn/PersonaMem-v2", "benchmark_text")

# 多模态记忆
mg = load_dataset("Ethan-Bei/Mem-Gallery")
ml = load_dataset("xiyuRenBill/MEMLENS")

# 代码记忆（targets 1 MB；history 2.2 GB 需 snapshot_download）
vmb = load_dataset("Tongyi-ConvAI/VibeMemBench", split="test")

# 垂直领域
apex = load_dataset("mercor/apex-agents")
```

```bash
# 代码记忆完整历史（2.2 GB）
hf download Tongyi-ConvAI/VibeMemBench --repo-type dataset --local-dir benchmark
```

---

*本清单只记录入口与口径，不含任何复现成绩。引用具体分数前请回到原论文核对 judge、子集与版本。*
