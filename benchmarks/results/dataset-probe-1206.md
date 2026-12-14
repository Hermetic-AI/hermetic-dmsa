# 数据集可运行性探测报告（2026-12-06）

数据根：`F:\ds`（仓库内 `datasets/` 为目录联接）。实测数字来自一次性探测脚本
（临时脚本，不属于仓库内容），结构化结果见同目录 `dataset-probe-1206.json`。

口径声明：本轮全部评测使用本地 Ollama `dmsa-eval-qwen3:4b`，判分为本地代理口径，
`official_score` 恒为 `null`；任何数字都不能与论文官方成绩对比。

## 1. 已落地条目实测规模

| 条目 | 路径 | 文件数 | 字节 |
|---|---|---:|---:|
| Calderwood & Harkness | `github/harveyai__harvey-labs_v2` | 58,875 | 3,005,796,889 |
| LongMemEval（清洗版） | `hf/xiaowu0162__longmemeval-cleaned` | 13 | 3.03 GB |
| VibeMemBench | `hf/Tongyi-ConvAI__VibeMemBench` | 3,659 | 2.33 GB |
| MedMemoryBench | `github/AQ-MedAI__MedMemoryBench` | 3,158 | 1,155,138,775 |
| MemBench | `github/import-myself__Membench` | 63 | 713,146,889 |
| Mem-Gallery | `hf/Ethan-Bei__Mem-Gallery` | 1,512 | 0.55 GB |
| memory-eval-zh | `hf/justis-xu__memory-eval-zh` | 8 | 0.49 GB |
| LongBench-v2 | `hf/THUDM__LongBench-v2` | 2 | 465,490,535 |
| BEAM + BEAM-10M | `hf/Mohammadta__BEAM*` | 24 | 0.45 GB |
| RoboMemArena 代码仓 | `github/OpenHelix-Team__RoboMemArena` | 1,226 | 451,192,215 |
| PersonaMem-v1 | `hf/bowen-upenn__PersonaMem-v1` | 7 | 0.25 GB |
| MemoryAgentBench | `hf/ai-hyz__MemoryAgentBench` | 6 | 0.08 GB |
| SWE-bench 系 | `hf/princeton-nlp__SWE-bench*` | 10 | 0.13 GB |
| Memora | `github/wangzhiran2015__Memora` | 27,736 | 122,474,309 |
| SWE-ContextBench | `github/jiayuanz3__SWEContextBench` | 1,076 | 154,892,582 |

（BEAM 仓库 3.69 GB 与 Mem-Gallery 0.55 GB 的字节数取自 `datasets/README.md` 的落地清单，
本轮未重算。）

## 2. 关键结构实测

| 数据集 | 实测 |
|---|---|
| LongMemEval S / oracle / M | 500 / 500 / 500 条记录（M 单文件 2.7 GB） |
| memory-eval-zh LongMemEval-S | **470 条**（`pruned_questions.json` 记录了被剔除题目与 460 个被移除的干扰会话） |
| LoCoMo（`locomo10.json` / `locomo10_zh.json`） | 各 10 段对话、1986 题；category 1:282 / 2:321 / 3:96 / 4:841 / 5:446（5 为 adversarial） |
| PersonaMem-v1 | 32k：589 题 / 37 上下文 / 7 题型；128k：2727 题 / 60 上下文；1M：2674 题 / 31 上下文 |
| MemoryAgentBench | Accurate_Retrieval 22 行 2000 题；Conflict_Resolution 8 行 800 题；Long_Range_Understanding 110 行 171 题；Test_Time_Learning 6 行 700 题 |
| BEAM 100K | 20 段；`probing_questions` 是字符串但**可 `ast.literal_eval` 解析**成 10 个类别（abstention / contradiction_resolution / event_ordering / information_extraction / instruction_following / knowledge_update / multi_session_reasoning / preference_following / summarization / temporal_reasoning），每段 20 题，字段含 `question` / `answer`（或 `ideal_answer` / `ideal_response`）/ `rubric` / `source_chat_ids` / `difficulty`；`chat` 为 3 批 × 60 条消息，带 `time_anchor` |
| BEAM 500K / 1M / 10M | 35 / 35 / 10 段，列结构同上（10M 多一列 `plans`） |
| LongBench-v2 | 503 题；官方卡片写明上下文 **8k–2M words**；字段为 `choice_A..D` + `answer` + 长 `context` |
| VibeMemBench | `test.parquet` 111 行，列与 SWE-bench 同构（`patch` / `test_patch` / `FAIL_TO_PASS` / `PASS_TO_PASS`）；`history/` 3,634 个文件 2.32 GB |
| Mem-Gallery | 20 个对话 JSON；每段含 `multi_session_dialogues`（14 个会话，键 `date` / `dialogues` / `session_id`）与 77 条 `human-annotated QAs`（带 `clue` 如 `D1:1`、`session_id`、`point`）；轮次键为 `user` / `assistant` / `round`，**部分轮次带 `image_id` / `input_image` / `image_caption`**（抽样对话中 47 轮涉及图像） |
| harvey-labs | `tasks/` 下 27 个法律业务目录；每个任务目录含 `task.json`（键 `criteria` / `deliverables` / `instructions` / `tags` / `title` / `work_type`）与 `documents/`（docx / xlsx / pptx / eml） |
| MedMemoryBench | `data/{MedMemoryBench, MedMemoryBench_EN, locomo}`；`persona_N/{background, eval}`，background 内为 `generated_events.json` / `generated_personas.json` |
| MemBench | `MemData/{FirstAgent, ThirdAgent}`；任务 JSON 单文件 14–68 MB（`aggregative` / `comparative` / `conditional` / `highlevel` / `knowledge_update` / `noisy` 等） |
| Memora | `data/{monthly, quarterly, weekly}` × 10 类 persona；`evals/{agent_eval, model_eval}` |
| SWE-bench | dev 225 / test 2294 / train 19008 行 |
| RoboMemArena | `evaluation_benchmark/` 含 `libero_fork`、`openpi_minimal_runtime`、`bddl`（机器人任务定义） |
| SWE-ContextBench | `cases/` 5 套（Full / Lite / Lite Past Experience / Multilingual / Verified） |
| 工具链仓库 | OmniMemEval `data/{beam, halumem, locomo, longmemeval, personamem_v2}`；agent-memory-leaderboard `data/{beam, clbench, locomo-refined, longmemeval-s, personamem, scriptmem}`；mem0ai `benchmarks/{beam, locomo, longmemeval}` |
| MEMLENS / voxmem / Awesome-Agent-Memory | 只有评测代码、prompt 或清单，仓库内无评测数据 |

## 3. 可运行性分档

### 3.1 本轮已跑（smoke 20 题，见第 4 节）

| 数据集 | 走哪条管线 |
|---|---|
| memory-eval-zh `longmemeval_s_cleaned_zh.json` | 既有 `longmemeval.load_dataset`，零改动；加 `--cjk` 与本地 judge |
| LoCoMo `locomo10.json` / `locomo10_zh.json` | 新增 `benchmarks/vertical/locomo.py` 适配 |
| PersonaMem-v1 `questions_32k.csv` | 新增 `benchmarks/vertical/personamem.py` 适配（MCQ 精确匹配） |
| MemoryAgentBench `Conflict_Resolution` | 新增 `benchmarks/vertical/mab.py` 适配 |
| BEAM 100K | 新增 `benchmarks/vertical/beam.py` 适配（probing 类别 + source_chat_ids 映射） |
| Mem-Gallery | 新增 `benchmarks/vertical/mem_gallery.py` 适配（默认跳过带 `question_image` 的题，图像轮次以 caption 文本降级） |

### 3.2 适配已就绪但本轮未跑（成本或规模原因）

| 数据集 | 未跑原因 |
|---|---|
| LongMemEval S / oracle / M（英文） | S 已有历史全量结果；M 单文件 2.7 GB，本轮未排 |
| PersonaMem-v1 128k / 1M | 上下文 128k / 1M token，写入与检索成本高，需单独排期 |
| MemoryAgentBench 其余三个子集 | Accurate_Retrieval 上下文约 1 MB/行；Long_Range_Understanding 约 1.7 MB/行且参考答案是长摘要（必须依赖 judge）；Test_Time_Learning 约 5.6 MB/行 |

### 3.3 本轮未跑：需要新 adapter 或外部能力（附实测取证）

| 数据集 | 取证结论 |
|---|---|
| BEAM 500K / 1M / 10M | adapter 与 100K 通用，但单段上下文 500K / 1M / 10M token，写入成本远超本轮预算；判分仍需按 `rubric` 走 judge |
| LongBench-v2 | 官方卡片：上下文 8k–2M words；本地 4b 模型 `num_ctx=8192` 无法容纳；该集也不隔离记忆 |
| Mem-Gallery 图像题 | adapter 已支持文本题；带 `question_image` 的题默认跳过，需要视觉模型才能评测（`--include-image-qa` 只会把图像问题当纯文本处理，不具备视觉信息） |
| VibeMemBench | 目标是 SWE-bench 式可执行测试（`FAIL_TO_PASS` / `test_patch`），需要代码 agent + 容器；`history/` 2.32 GB 轨迹 |
| SWE-bench 系 / SWE-ContextBench | 需要代码 agent 框架与容器镜像（本机 docker 可用，但本轮未搭建） |
| MedMemoryBench | 数据已落地，但依赖缺 `transformers` / `litellm` / `faiss-cpu` / `sentence-transformers` / `langchain*` / `spacy` / `nltk` / `scikit-learn`（`.venv` 只有 `openai`） |
| MemBench | 数据已落地，但 `requirements.txt` 仍是 git-lfs 指针（未解出），依赖清单不可读 |
| Memora | 依赖需按 `evals/model_eval` 与 `evals/agent_eval` 两套分别安装，本轮未安装 |
| harvey-labs | `task.json` 是**交付物级**任务（`criteria` / `deliverables` / `instructions`），配 docx / xlsx / pptx / eml 文档；不是 QA 口径，需要文档解析 + rubric 评测 |
| RoboMemArena | 需要 mujoco 与 LIBERO 运行时（均未安装）以及仿真环境 |
| MEMLENS | 仓库只有评测代码（`eval.py` / `llm_judge.py` / `judge_prompts`），数据在 extended 档未拉取；`transformers` / `torch` 未安装 |
| voxmem | 音频 64 GB 未纳入；本机 `ffmpeg` 未安装 |

环境取证：`docker` 可用；`git-lfs`、`ffmpeg` 缺失；`.venv` 内 `openai` 已装，
`datasets` / `litellm` / `mujoco` / `libero` / `transformers` / `torch` 均未安装。

## 4. 本轮 smoke 结果

统一设置：每数据集顺序取前 20 题；3 臂 `no_memory` / `sparse_evidence` /
`recency_evidence`；`top_k=5`、每条证据最多 1200 字符；模型
`dmsa-eval-qwen3:4b`；全部 0 错误。下表为原始确定性指标，judge 列为
**修复中文解析后的离线重判**（`*-reparsed.json`，未重新调用模型）。

| 数据集 | 臂 | answer acc | e2e acc | mean F1 | evidence recall | judge acc（未标定） |
|---|---|---:|---:|---:|---:|---:|
| LongMemEval-zh（470 题中前 20） | no_memory | 0.05 | 0.05 | 0.035 | 0.00 | 0.583 (12) |
| | sparse | **0.40** | **0.40** | 0.497 | **0.80** | **0.882 (17)** |
| | recency | 0.00 | 0.00 | 0.151 | 0.20 | 0.400 (15) |
| LoCoMo-en（前 20，均为 cat2） | no_memory | 0.05 | 0.05 | 0.069 | 0.00 | 0.250 (20) |
| | sparse | 0.00 | 0.00 | 0.060 | **0.45** | 0.400 (20) |
| | recency | 0.05 | 0.05 | 0.053 | 0.00 | 0.400 (20) |
| LoCoMo-zh（前 20，均为 cat2） | no_memory | 0.00 | 0.00 | 0.057 | 0.00 | 0.333 (18) |
| | sparse | 0.00 | 0.00 | 0.123 | **0.40** | 0.316 (19) |
| | recency | 0.00 | 0.00 | 0.071 | 0.00 | 0.684 (19) |
| PersonaMem-v1 32k（MCQ） | no_memory | 0.10 | 0.10 | 0.133 | — | MCQ 0.35 |
| | sparse | 0.00 | 0.00 | 0.031 | — | **MCQ 0.55** |
| | recency | 0.05 | 0.05 | 0.071 | — | MCQ 0.45 |
| MAB Conflict_Resolution（前 20） | no_memory | 0.00 | 0.00 | 0.014 | 无 gold | 0.050 (20) |
| | sparse | 0.10 | 0.10 | 0.100 | 无 gold | 0.300 (20) |
| | recency | 0.00 | 0.00 | 0.000 | 无 gold | 0.350 (20) |
| BEAM-100K（第 1 段对话，10 类各 2 题） | no_memory | 0.00 | 0.00 | 0.176 | 0.00 (18) | 0.643 (14) |
| | sparse | 0.00 | 0.00 | 0.143 | **0.944 (18)** | 0.667 (12) |
| | recency | 0.00 | 0.00 | 0.127 | 1.000 (18) | 0.429 (14) |
| Mem-Gallery（首个对话文件前 20 道文本题） | no_memory | 0.00 | 0.00 | 0.046 | 0.00 (20) | 0.450 (20) |
| | sparse | **0.10** | **0.10** | 0.132 | **0.50 (20)** | 0.412 (17) |
| | recency | 0.00 | 0.00 | 0.061 | 0.00 (20) | 0.421 (19) |

BEAM 的 substring / F1 近乎全 0，是因为其 gold 多为长句/要点，短答案无法逐字命中；
**证据召回是该集更有区分度的指标**（sparse 0.944，recency 1.000——第 1 段对话只有
3 个批次，recency 天然覆盖全部会话）。Mem-Gallery 的 sparse 召回为 0.50，
与 LoCoMo 接近；该结果只覆盖首个对话文件的前 20 道文本题。

**解读边界**：20 题小样本，且 LoCoMo 前 20 题恰好全部是 category 2（时间推理），
不能代表整体；各数据集前 20 题的选取方式也不同（LongMemEval-zh 是文件顺序，
PersonaMem 是 CSV 顺序，BEAM 是第一段对话的 10 类各 2 题）。这些数字只证明
"管线能跑通、指标能区分臂"，**不构成榜单成绩或优劣结论**。

## 5. 已知风险与偏差

1. **本地 4b judge 会误判**。2 题验证阶段已观测到：MemoryAgentBench Conflict_Resolution
   第 1 题参考答案是 `Belgium`，模型答 `Germany`，judge 仍判 `CORRECT`。
   因此 `judge_accuracy_unverified` 只能当参考，不能作为结论依据。
2. **中文数据集的既有确定性判分结构性失效**。`qa.normalize` 与 `gate.ordered_terms`
   用 `[^a-z0-9]+`，会把中文整段抹掉，导致 substring / token-F1 恒为 0、弃答门覆盖度恒为 1.0。
   本轮新增 `benchmarks/vertical/cjk.py` 作为**评测侧补充口径**，未改动既有模块，
   因此不影响任何历史结果的复现。
3. **LoCoMo 证据召回偏低**。前 20 题（均为 cat2）sparse 的 gold 会话召回为 0.45（en）/ 0.40（zh），
   recency 为 0；既有检索在该集上的表现明显弱于 LongMemEval-zh 的 0.80。
   这是检索策略特性而非 adapter 缺陷，但 20 题不足以定位原因。
4. **新增依赖**：`pyarrow 26.0.1` 本轮装入 `.venv`（未写入 `pyproject.toml`），仅用于读 parquet。
5. **既有超限文件**：`benchmarks/vertical/qa.py` 为 316 行，超过 AGENTS.md 的 300 行上限；
   本轮未改动该文件，以免影响历史结果复现。
6. 所有新结果均使用新文件名，未改动任何既有结果 JSON；策略开关、门禁与预算默认值全部保持原值。
7. **judge 解析器缺陷已修复**：初版只识别英文 `CORRECT/INCORRECT`，中文输出大量 `UNPARSED`。
   现已支持「正确/错误」与首个显式 `Verdict:` 标记，并对已落盘的 raw 做离线重解析
   （`*-reparsed.json`，原 JSON 未覆盖、未重新调用模型）。重判后 LongMemEval-zh 仍有
   3–8 条 UNPARSED，说明 4b judge 的指令跟随本身不稳定。
