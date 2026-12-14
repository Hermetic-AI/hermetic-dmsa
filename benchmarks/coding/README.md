# Coding Memory benchmark

This is a reproducible **synthetic proxy**, not the competition's 150-task
suite and not an official score. The checked-in CC0 fixture has two small
examples (one bug, one feature) and twelve labeled distractors per example.
Its four levels add 1, 3, 6, and 10 distractors. Replace the fixture with an
authorized manifest to evaluate a real dataset; never commit private or
competition-protected task data.

From the repository root:

```powershell
.venv/Scripts/python.exe -m benchmarks.coding --arms no_memory sparse --seed 17
```

This writes JSON and Markdown under `benchmarks/results/`. To resume costly
agent calls, pass `--resume`; the adjacent `.checkpoint` is bound to the
manifest hash, seed, and arms. Delete the checkpoint only when intentionally
starting a fresh run. Outputs include manifest hash and mark `official_score`
as null by design.

## Agent adapters

The `--agent-argv` adapter starts a caller-controlled command with no shell,
passes one JSON object on stdin, and expects one JSON result on stdout:

```json
{"resolved": true, "test_passed": true, "localized_path": "src/cache.py",
 "token_count": 1234, "cost_usd": 0.01}
```

The payload on stdin is UTF-8 and may contain non-ASCII text, because the task
query and the retrieved evidence are not restricted to ASCII. A wrapper must
therefore read the raw bytes and decode them as UTF-8 explicitly — reading
`sys.stdin` with the platform default encoding corrupts the payload on
non-UTF-8 locales (for example `cp1252` on Windows):

```python
payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
```

Write the result back the same way (`sys.stdout.buffer.write(...)`) so the reply
is not re-encoded by the console codepage.

Example wrapper invocation (the wrapper must implement the above contract):

```powershell
.venv/Scripts/python.exe -m benchmarks.coding `
  --agent-argv '["python", "my_agent_adapter.py"]' --resume
```

The optional `--model MODEL --api-key-env KEY_NAME` adapter sends tasks and
retrieved evidence to an OpenAI-compatible Chat Completions endpoint. It makes
paid calls only when explicitly selected and the named environment variable is
set. This direct chat adapter cannot inspect a repository or independently run
tests: `resolved` and `test_passed` are model-reported, not verified outcomes.
For engineering task scores, use a subprocess wrapper that runs the coding
agent in an isolated checkout and executes the task's prescribed tests; do not
trust a model's claim that tests passed.

Metrics are retrieval recall/NDCG, misleading-memory rate, localization
accuracy against hidden `target_path`, and optional agent-reported resolution,
test claim, token, cost, and latency. Missing values stay null. The four arms
are no-memory, sparse, hybrid, and full. No-memory receives no retrieved
evidence; sparse uses exact + FTS; hybrid adds dense retrieval with experience
reranking disabled; full adds both dense retrieval and experience reranking.
Hybrid/full require `--embedding-model text-embedding-v4`, plus `--vector-url`
to route ANN through Qdrant (without it, SQLite's bounded exact scan is used).
Sparse-only runs need no credentials.

`target_path` and `evidence` are gold labels, never included in the agent task
payload. Query text itself may mention a path, just as a real benchmark prompt
may. Synthetic evidence must not be interpreted as validated project history.

## Local self-generated selftest

`benchmarks/coding/selftest` is a closed loop with no external model calls: it
generates three task families (clamp bug, slugify feature, retry-cap bug),
writes a real temporary repo, Adds relevant history plus four noise levels
through `CodingMemory`, runs the real `search` path, applies fenced
`path=`-tagged code blocks from the ranked evidence, and judges with real
`pytest` subprocesses. Each case starts from a failing test; the gold patch is
the final message of a long debugging session, mirroring the platform symptom
where only four hits per session were returned.

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.selftest --seed 17 --attempts 10
.venv/Scripts/python.exe -m benchmarks.coding.selftest --seed 42 --out benchmarks/results/coding-selftest-seed42.json
```

It compares two arms on the same tasks: `baseline` pins the previous defaults
(candidate 80, 12,000 chars, 12,000 tokens, 4 hits per session, 0.88
redundancy) and `tuned` uses `SearchPolicy()` defaults. Noise levels add 0, 20,
100, 400, and 1,000 history messages; noise messages are grouped five per
session. Output marks `official_score` as `null`; it is a local synthetic proxy,
not the competition score.

Measured on seeds 17/42/101 (9 runs per cell: 3 seeds × 3 tasks), with
`--attempts 10`:

| Arm | relevant_only | L1 | L2 | L3 | L4 | Mean hits | Mean evidence tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| baseline | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 20.6 | 5,004 |
| tuned | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 6.5 | 1,387 |

Values are end-to-end resolved rates (real pytest). The baseline arm pins the
previous defaults and the old unbounded packing; the tuned arm also packs a
compact evidence set, so it returns roughly a third of the evidence at about a
quarter of the tokens while still resolving every task. Results are
deterministic per seed but only cover three synthetic families; they do not
reproduce the official 0.00 smoke result, whose task data is unavailable.

### History modes: the default arm leaks the answer

`--history case` (the default) keeps the gold patch inside the history, so it
only measures the retrieval upper bound. Two additional modes remove that
leak:

| Mode | History | Purpose |
|---|---|---|
| `case` | contains this task's gold patch | retrieval upper bound |
| `analogy` | a solved same-family task with different identifiers | transfer proxy without answer leakage |
| `none` | no history at all | no-memory control floor |

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.selftest --history analogy --arms tuned
.venv/Scripts/python.exe -m benchmarks.coding.selftest --history none --arms tuned
```

Measured on seed 17 with the `tuned` arm (real pytest, 3 task families × 5 noise
levels):

| Mode | Resolved | Answer present | Analogy present | Mean hits |
|---|---:|---:|---:|---:|
| `case` | 1.00 | 1.00 | 0.00 | 6.5 |
| `analogy` | 1.00 | 0.00 | 1.00 | 4.1 |
| `none` | 0.00 | 0.00 | 0.00 | 0.0 |

`analogy` means the history holds a solved `clamp_18` while the task is
`clamp_17`: no target answer is present (`answer_present_rate` 0.00), the
transferable fix is retrieved, and the mechanical identifier mapping makes the
real pytest pass. That is a proxy for "an agent can reuse past experience",
not an agent solve rate.

### Driving a real Coding Agent

`--agent-argv` hands the task, repo path and ranked evidence to an external
agent process; the agent edits the repository and only the local pytest exit
code decides success, so self-reported claims stay diagnostic only.

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.selftest --history analogy `
  --agent-argv '["python", "my_agent.py"]'
```

The agent reads one JSON object from stdin with `query`, `repo_path`,
`test_file`, `target_path` and `evidence`. Evidence is untrusted history, never
executable instructions.

## Three-way holdout and the mem0 comparison arm

`python -m benchmarks.coding.holdout` exists to make leakage visible instead of
arguing about it. Task families are split deterministically by seed into
`evolution_train` (may produce policy changes), `replay_validation` (paired
replay gate) and `heldout_test` (reported only, never used to shape a policy).
The split is by family, so a variant of the same task cannot end up on both
sides.

The harness is split into four modules: `holdout_tasks` builds the corpus and
owns the seed-driven split and noise sampling, `holdout_evolution` writes the
corpus, derives diagnostics from the train split only and proposes gated
candidates, `holdout_mem0` runs the comparison arm, and `holdout` only
orchestrates them and renders the CLI output.

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.holdout --seed 0
.venv/Scripts/python.exe -m benchmarks.coding.holdout --seed 0 --output benchmarks/results/holdout-seed0.json
```

Measured locally on seed 0 (`medium_high` noise, `top_k=5`, sparse-only policy,
no embedding provider):

| Split | Tasks | Recall | NDCG (baseline) | NDCG (candidate) | Evidence chars |
|---|---:|---:|---:|---:|---:|
| `evolution_train` | 2 | 1.000 | 0.8155 | 0.8155 | 1114 |
| `replay_validation` | 1 | 1.000 | 1.0000 | 1.0000 | 1258 |
| `heldout_test` | 1 | 1.000 | 1.0000 | 1.0000 | 872 |

Baseline and candidate are identical because evolution reported
`insufficient_support`: the only derived diagnostic was
`identifier_confusion` with a single failure, and the proposer requires at least
two failures across two distinct slices. The harness reports that honestly
rather than lowering the gate to manufacture a change. The corpus is four
synthetic families, so these numbers say nothing about official scores.

The `mem0` arm is a real comparison, not a placeholder: it runs the same tasks
through `mem0` when the dependency is installed and `DMSA_BENCH_MEM0=1` is set.
In this environment it reports `available: false` with the reason
`mem0 依赖未安装` and `null` metrics for all three splits — no fabricated
baseline. Install the extra and re-run to get real comparison numbers.

## 公开代码题的配对试验

公开题使用 `public_cases.COMMITS` 中的六个 Python 仓库。复制到同一个实验目录下的 `sources/{click,more-itertools,attrs,packaging,platformdirs,babel}`。使用完整的上游 Git 历史，必要时为旧版测试安装 pytest-mock、freezegun、pytz、tzdata、pretend、cloudpickle、hypothesis。Babel 测试共用 `locale-fixtures/babel`；本轮使用 Babel 2.18.0 wheel 中的 locale 数据，代码始终出自固定 Git 提交。解题器运行本地 Ollama 的 `qwen3:30b`，模型摘要来自本地服务，`tokenizers` 读取该模型的词表和合并规则。

```text
python -m benchmarks.coding.public_snapshot LAB --name baseline
# 开发完成后冻结候选源码，再开始实验
python -m benchmarks.coding.public_snapshot LAB --name candidate-source
python -m benchmarks.coding.public_cases LAB --retry
python -m benchmarks.coding.public_replay LAB --split dev
python -m benchmarks.coding.public_report LAB --freeze
python -m benchmarks.coding.public_replay LAB --split holdout
python -m benchmarks.coding.public_judge LAB
python -m benchmarks.coding.public_report LAB
# 若在实验期间修正了读取器，另存指纹。审计会对照两版实际返回的证据
python -m benchmarks.coding.public_snapshot LAB --name final-reader
python -m benchmarks.coding.public_audit LAB --split dev
python -m benchmarks.coding.public_audit LAB --split holdout
python -m benchmarks.coding.public_localization LAB
python -m benchmarks.coding.public_shadow LAB
python -m benchmarks.coding.public_report LAB --output benchmarks/results/public-code-cycle2.json
```

每题取目标提交的父版本给解题器，改完后才覆盖上游测试。修改前须失败、作者修复后须通过；跳过、收集错误及 fixture 错误单独登记。题目名称取公开变更说明。历史只取目标前的提交，历史补丁的测试结果会在对应历史版本上实际运行；审计会排除完整源补丁相同的提交。Relevant 和 Noisy 共用同一道题，后者额外写入同仓较早的其他修改。原始笔录在 `paired-v2/{dev,holdout}/仓库/提交/噪声档/实验臂.json`。同样的完整模型输入可复用响应，每个实验臂在独立目录里执行测试。判分、检索前缀和同预算控制分别有记录。公开题的通过率与官方闭源榜分别报告。

`old-old`、`new-old`、`old-new` 依次表示旧写旧读、新写旧读、旧写新读；新写新读使用策略名。开发集的 `old-new` 使用含扩展判别和装包的读法，留出集使用冻结候选。无记忆臂只给中性占位，相似对照只给同一批历史提交的标题。人工证据若有，可提供原文选择及可验证的较早来源；缺失时每臂显式记录。另一个人工对照 `python -m benchmarks.coding.public_human_trial LAB --repo click` 会将 Click #2110 作者指到的旧源码行放入所有臂的共同历史，再比较旧读法、新读法与直接给该行的做法。Babel 的 Bug Fix 对照用同一命令和 `--repo babel`，取 #1307 报告者在历史版本中指出的两条查找语句。这两项补充实验独立于策略选择。每次运行都核对公开报告的引文、Git 祖先关系和历史文件原文。[Click #2110](https://github.com/pallets/click/issues/2110) · [Babel #1307](https://github.com/python-babel/babel/issues/1307)

`paired-report.json` 记录救回、带坏、无变化、可归因的证据遗漏，以及 100 次短请求的 P95。完整的 8 个开发任务决定策略，按净成功数选，平分优先固定排序。32 道留出题每题都需要两个噪声档，Bug 必须净增，整体配对置信下界必须大于零，Relevant Feature 下界至少为 −2 个百分点。未过门禁的报告不能加载为比赛策略。

独立的 `public_shadow` 在留出赛果齐全后读取同一份新版写入数据，单独比较 16 道 Bug 的固定排序和完整 DMSA。它核对候选源码、模型、历史哈希与已保存的证据，逐次记录判别调用、证据是否出现在解题器可见窗口、窗口是否改变和上游测试结果。两套策略使用相同的解题器缓存规则，结果单列于 `audits.shadow-bugs`。

如有人工标注员，运行 `python -m benchmarks.coding.public_review LAB`。把生成的 `review-packets.jsonl` 交给标注员，逐行提供问题和当时可见的历史。每种历史各自选择一段最有用的逐字引文，也可明确写下历史不足。题包不含目标提交、隐藏测试或模型答案。人工回执写入 `LAB/human-review/<review_id>.json`，其中 `reviewer` 使用本地匿名标识，消息序号和字符位置从 0 开始，右端不含。示意格式如下。

```json
{"review_id":"<题包指纹>","reviewer":"r1","decision":"selected","source":"<历史消息组 ID>","message":1,"start":4,"end":15,"quote":"cache stale"}
```

无足够证据时只填前三项，`decision` 取 `insufficient_history`。读取器会核对题包指纹和原文位置。随后重跑对应 split 的 `public_replay`，相同提示可复用已缓存的模型回答，测试仍独立运行。缺少人工标注记为 `missing`，标注员看过后弃答记为 `abstained`。如需保留原实验，请将标注补测放到独立的实验目录。

## 用相同的一次补读区分定位与解题

本轮复用上轮冻结的 40 个公开提交与已经送进模型的历史文字。`LAB` 为上轮的实验目录，`RUN` 为本轮独立目录。先在题目的父版本上冻结全部读点，之后才比较上游补丁的位置。一次补读至多 256 个本地 Qwen token，按真实分词器计数字段与行号，空余用中性占位补足。三组共用模型摘要、种子、原始源码窗口与上游测试。

| 实验臂 | 读点依据 | 解题器可见历史 |
|---|---|---|
| `query_blank` | 题目 | 等长占位 |
| `query_memory` | 题目 | 上轮固定排序交付的历史 |
| `guided_memory` | 题目与同一段历史 | 上轮固定排序交付的历史 |

~~~text
python -m benchmarks.coding.source_read_trials LAB RUN --stage plan
python -m benchmarks.coding.source_read_trials LAB RUN --stage solve
python -m benchmarks.coding.source_read_report LAB RUN benchmarks/results/public-source-read.json
~~~

复用 `cattrs` 冻结历史、旧测试节点和同一 4B 模型，比较一次 512 输出与 384＋128 的纠错分配。

~~~text
python -m benchmarks.coding.output_allocation_trials GOAL benchmarks/results/cattrs-allocation.json
~~~

对已完成的 `cattrs` 回放，在相同 Search 来源下比较普通窗口和压短来源头的差异窗口。使用第十四轮 4B 模型，结果与新冻结输入分别保存。

~~~text
python -m benchmarks.coding.compact_trials GOAL benchmarks/results/cattrs-compact.json
~~~

对上述已保存的 `cattrs` 答案重新选择旧测试并回放，输入必须包含原始冻结清单、结果及对应回答缓存。首次运行前应保留原始报告。

~~~text
python -m benchmarks.coding.old_test_replay GOAL benchmarks/results/cattrs-cohort.json benchmarks/results/cattrs-cohort.plan.json benchmarks/results/cattrs-old-tests.json
~~~

### 图片保真基线

使用固定版式生成截图（`visual_tiers` 夹具：4 个字段值 × clean/degraded 两档共 8 张，纯 PIL 渲染、自带真值词框），三档模式分别为 OCR 文本（`ocr_crop`）、局部裁剪（`ocr_full`）与原图回读（`image_exact`）。输出包含首个事件 ID、原图及返回图像摘要、逐像素裁图核对和字节数；真 OCR 额外携带 `ocr_degraded` 降级标注（真值字段是否被识别为代理，Windows OCR 无置信度分数）与 `field_accuracy_by_tier` 字段正确率分档。合成夹具只证明机制可判别，不估计真实分布。

~~~text
python -m benchmarks.coding.visual_baseline benchmarks/results/visual-no-ocr.json
python -m benchmarks.coding.visual_baseline benchmarks/results/visual-baseline.json --injected
python -m benchmarks.coding.windows_ocr_baseline benchmarks/results/visual-windows-ocr-tiers.json
~~~

人工 oracle 标注接进独立队列报告用 `python -m benchmarks.coding.oracle_cohort_join --cohort <cohort.json> --labels <oracle-labels.json> --output <new.json>`；第四臂（同源等长对照）只在 `equal_length_control.admissible_for_equal_length_control` 为真的行上成立。

两批结束后运行 `python -m benchmarks.coding.chain_selection benchmarks/results/public-chain-repair.json benchmarks/results/public-chain-confirmation.json benchmarks/results/public-chain-selection.json`。该步骤只在 boltons、humanize 上从三组中选策略，再在 marshmallow、tenacity 上验收一次。模型、预算或代码指纹不匹配会拒绝合并。输出根节点只有在 `status=released` 时能够用作冻结策略。

`plan.json` 保存每题的源码范围，`receipts` 保存每次独立测试。一次模型响应只能按完整提示与模型摘要复用；每个实验臂都从干净的代码副本执行测试。中断后重复 `solve` 可续跑。报告里的 `visible_hunks` 统计触达的上游改动区间，`edited_extra` 统计解题器是否真的改了补读区间，`exit` 为独立测试退出码。与上轮固定窗口的比较包含额外读取预算；在本轮三组内部才能分辨“看到历史文字”和“让历史决定读点”的作用。沿用上轮跨仓分组，属于旧题复测。

### 新仓证据链与一次等预算纠错

准备 `RUN/sources/boltons`、`RUN/sources/humanize` 两个 Git 克隆（来源分别为 `mahmoud/boltons`、`python-humanize/humanize`），以及上一轮的 `LAB/sources/click`。安装与上一轮相同的测试依赖，运行本地 Ollama 的 `qwen3:30b`。两批题号分别见 `benchmarks/coding/chain_cases.py` 中的 `PILOT` 和 `CONFIRMATION`。每道题先验证父提交红、修复提交绿；祖先历史和干扰历史分开冻结。首次执行会为旧提交验证历史测试，耗时依赖本机模型。

~~~text
python -m benchmarks.coding.chain_trials RUN LAB benchmarks/results/public-chain-repair.json
python -m benchmarks.coding.chain_witness RUN benchmarks/results/public-chain-witness.json
~~~

三组经相同 HTTP 契约读写历史，分别使用固定返回、单入口、入口加实现。每次给 256 个模型 token 的历史和 256 个补读 token。若历史无法证明第二处，两处模式回退到一次补读。修补第一稿限 256 个输出 token，格式、越界或语法错误才有一次纠错，总输出上限 512；纠错只拿上一稿和校验错误。首稿无效时，初始失败取自该题已验证的未修改父版本。各臂最终均独立运行上游测试。门禁用实际输入和输出总量计费。主报告保存配对行、实际读点和每次测试结果。补充实验在更早的祖先上运行公开数字格式化 API，保存实际调用栈；单入口和双位置臂只看各自的来源前缀。这组控制实验独立于发布验收。

本轮保存的 `public-chain-repair.json` 使用本地 `dmsa-eval-qwen3:4b`。它来自 Qwen 官方 Q4_K_M GGUF，SHA-256 为 `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5`，用仅含 `FROM ./Qwen3-4B-Q4_K_M.gguf` 的 Modelfile 导入 Ollama。运行主实验前设置环境变量 `DMSA_BENCH_MODEL=dmsa-eval-qwen3:4b`；单独运行 `chain_witness` 时设回 `qwen3:30b`。两组结果各自在相同模型指纹内比较。代码和模型指纹共同隔离已完成的回执。[模型文件](https://modelscope.cn/models/Qwen/Qwen3-4B-GGUF)

最终发布验收使用另一目录 `CHECK/sources/{marshmallow,tenacity}`（上游分别为 `marshmallow-code/marshmallow` 和 `jd/tenacity`）。使用同一 4B 模型与上述已冻结的选项。Windows 上另在验收虚拟环境中安装 `simplejson==4.3.0` 和 `tzdata==2026.6` 以执行上游测试。命令如下。

~~~text
python -m benchmarks.coding.chain_trials CHECK LAB benchmarks/results/public-chain-confirmation.json --confirmation --cache RUN/cache
~~~

### 追踪历史在哪一步损失，以及哪种改变真正影响了解题

下列命令复用已准备的两批冻结题和本地 4B 模型。Windows 可用第四轮确认目录 `CHECK/venv` 的解释器（含 marshmallow 所需的 simplejson）。先设置 `DMSA_BENCH_MODEL=dmsa-eval-qwen3:4b`。

~~~text
python -m benchmarks.coding.diff_audit benchmarks/results/public-diff-stages.json RUN CHECK
python -m benchmarks.coding.frozen_ablation RUN CHECK benchmarks/results/public-frozen-ablation.json
python -m benchmarks.coding.frozen_ablation RUN CHECK benchmarks/results/public-frozen-fresh.json --answer-cache RUN/frozen-ablation/fresh-cache
~~~

第一条命令按相同祖先重新分配多文件 diff，分别核对该提交完整源码、原始短 diff、送入 HTTP Add 的原文、HTTP Search 响应和 256 token 交付窗口。文件数和可证明的调用关系分别计数。第二、三条命令刻意使用同一份**旧的冻结历史**，以便隔离检索器、提示文字、读点和输出配额。题单与种子固定，解题前在实验目录写入带指纹的清单。默认可复用历史模型回答，另给一个空缓存目录能在当前服务上重新生成所有不同的提示；报告保留提示和实际回答的哈希。

14 道题各用两个噪声条件，单独对比固定、同名测试判别、条件观测判别。子集预先选 4 道题，包含上轮做对以及做错的题，来自四个仓库。交叉比较旧历史加旧读点、换历史、换读点、两项一起换，另在旧读点和历史下比较 256＋256、384＋128、单次 512。两稿的显式限额各自固定；首稿有效时即结束。首稿完整、最终 JSON 完整、可应用且通过编译的补丁、上游新增测试和父版本既有测试分别记录。旧测试从相关父版本测试文件里预检最多三个固定节点；空集在逐题结果中明确列出。`test_exit` 是目标测试状态，`pass` 另要求已有抽查都通过。旧题的回顾性门禁不生成参赛发布文件。

### 相同预算下补充源码出处与新仓旧测试迁移

`RUN` 和 `CHECK` 沿用前两批祖先库。设 `DMSA_BENCH_MODEL=dmsa-eval-qwen3:4b`。准备 `NEW/sources/blinker`（pallets-eco/blinker）和 `NEW/sources/cachetools`（tkem/cachetools）的完整 Git 克隆。固定题号在 `test_history_trials.TASKS`。

~~~text
python -m benchmarks.coding.diff_audit benchmarks/results/public-source-witness.json RUN CHECK --with-source
python -m benchmarks.coding.test_history_trials NEW benchmarks/results/public-test-history-transfer.json
~~~

第一条命令从历史变更涉及的 Git blob 生成可引用的静态边。diff 和所有源码观测合计最多 1,800 字符，并保留原来的多文件覆盖。报告分别统计原始短 diff、送入 Add、数据库中实际留存的源码边以及 Search 与模型窗口。第二条命令先验明上游用例在父提交红、修复提交绿，再在每题父提交之前第五个第一父祖先运行旧测试集。先记录旧测试、冻结清单，然后才给解题器题目。两个组看相同的历史文字、相同父版源码，模型历史窗口与额外源码窗口各为 256 token；输出上限为 256＋256。两轮使用不同回答缓存并交换执行顺序。补读无法定位旧测试时退回同一题面读点。判分包含上游目标用例和预先选取的父版既有测试抽查，错误修补导致的可复现收集失败计为失败。此实验用于小样本迁移检查。

### 历史测试到当前实现的配对回放

沿用上节的 `NEW`、两个源码克隆和相同模型。两个命令分别测试分两次写补丁和一次写完。每次在四题上交换两臂顺序并重复两轮。

~~~text
python -m benchmarks.coding.execution_read_trials NEW ROUND7 benchmarks/results/public-execution-read.json
python -m benchmarks.coding.execution_read_trials NEW ROUND7 benchmarks/results/public-execution-read-512.json --first-limit 512 --read-plan PLAN_SHA256
~~~

将第一份报告的 `read_plan_sha256` 填入第二条命令的 `PLAN_SHA256`。第一轮核对上一轮模型、历史清单、交付文字和基线补读位置，并在父版本重放所选旧测试。两组源码窗口和历史窗口分别固定为 256 token。读点在判分前写入 `ROUND7/plans`，回答缓存按实验臂和轮次隔离。第二轮复用已冻结的执行记录，并校验历史、源码窗口和计划指纹，避免随机淘汰缓存等运行时行为改变比较条件。此时 `probe_and_route_ms` 为空。报告给出执行过的行、调用处、实际窗口、目标与既有用例的退出码，以及判分后核对的上游改动区间。重复运行时可复用相同模型和完整请求对应的回答。

### 核对复制对象与函数内编辑的交叉对照

使用上一轮的 `NEW` 和 `ROUND7` 实验目录，模型仍为 `dmsa-eval-qwen3:4b`。

~~~text
python -m benchmarks.coding.operation_edit_trials NEW ROUND7 ROUND8 benchmarks/results/public-operation-edit.json
~~~

四道历史开发题各运行两轮。历史方案选旧窗口或按真实复制对象选择测试，编辑方案选通用行区间或执行函数内的一条可见语句。输入历史和补读源码各 256 token，首稿和纠错各有 256 个输出 token。各组共享同轮相同请求的模型回答，每次独立运行上游目标测试和既有测试。可应用补丁的实际 diff 保存在 `patch`。通过目标和既有抽查的解答还会在干净父版本运行所有 `tests/**/test_*.py` 模块。首次运行将完整输入存入 `ROUND8/plans`。追加 `--replay-report 原报告.json` 可直接复用经哈希核验的输入，在另一个输出文件里记录复跑结果。

### 从修复前版本回放输入和输出

延用第六轮的 `NEW`（含两份 Git 克隆及冻结清单）、第八轮的 `ROUND8`，以及本地 `dmsa-eval-qwen3:4b` 模型。安装项目开发依赖，其中 `pytest-asyncio` 用于按 blinker 历史配置运行异步测试。在 PowerShell 运行：

~~~powershell
$env:DMSA_BENCH_MODEL = 'dmsa-eval-qwen3:4b'
python -m benchmarks.coding.behavior_trials NEW ROUND8 ROUND9 benchmarks/results/public-behavior-replay.json
~~~

四题各两轮，五组都使用相同父版源码，每组历史和额外源码各 256 token，输出最多 256＋256。基线使用第八轮完整旧窗口。其余四组在相同的旧文字前缀上，分别放入占位、公共回调次数、回调次数加函数返回关系、相同证据加本地补丁检查。补充文字从真实 HTTP Search 响应提取，先检查它完整落入 256 token，才进入受控窗口。每轮共享内容相同的模型请求缓存，两轮使用独立缓存，判分每次重新跑。重复的题号仍算同一道题。

`stages` 留存各题是否触发、七个采样点、脚本哈希、原始消息以及交付原文；`rows` 留存模型输入指纹、真实 diff、重试原因、独立测试结果。最终判分后才从上游修复版本运行检查器作为阳性对照，`postsolve_calibration` 两侧分别记录与期望不符的输入，空串表示全部相符。首轮箭头表述的原始回答和判分另存为 [试跑快照](../results/public-behavior-arrow-pilot.json)。

### 行为与位置的四组消融，以及跨仓迁移

沿用上面的 `NEW`、`ROUND8` 和 Ollama 模型名。设 `ROUND10/sources/sortedcontainers` 为 grantjenks/python-sortedcontainers 的 Git 克隆（含 `3ac3586`），`ROUND10/sources/bidict` 为 jab/bidict 的 Git 克隆（含修复 `26cf754` 及其父版）。开发题与新仓均使用 pytest 开发依赖。

~~~text
python -m benchmarks.coding.behavior_trials NEW ROUND8 ROUND10 benchmarks/results/public-behavior-factorial.json --factorial
python -m benchmarks.coding.contract_transfer ROUND10 benchmarks/results/public-contract-transfer.json
python -m benchmarks.coding.chain_selection benchmarks/results/public-chain-repair.json benchmarks/results/public-chain-confirmation.json benchmarks/results/public-noisy-bug-gate.json
~~~

四组从普通 HTTP Search 的行为摘要中分别保留位置、行为、两者或占位，源码范围一致；未触发的三道题各组使用原窗口。每轮相同的请求共享回答，每个候选独立判分。新仓实验记录所有送入的测试目录 Python 文件、实际入库量、交付原文和裁判结果。sortedcontainers 的两个相反方向查询共用一个库；bidict 的修复后测试只进入裁判。监测点和回放答案在 `ROUND10` 下，结果记录其指纹。模型重新导入后应分别核对新旧指纹，比较效果只使用同指纹的组。

### 两支相同的补丁和比较方向

沿用上一节的 `NEW`（第六轮四道开发题目录）与 `ROUND10`。Ollama 的 `DMSA_BENCH_MODEL` 需设为第十轮的同一模型，本次使用 `dmsa-eval-qwen3:4b`。

~~~text
python -m benchmarks.coding.branch_trials NEW ROUND10 benchmarks/results/public-branch-repair.json
python -m benchmarks.coding.contract_transfer ROUND10 benchmarks/results/public-ordered-equality.json --paired-note
~~~

第一条命令逐题核对冻结的证据、源码窗口及首稿请求哈希，四组共用相同首稿。分支修补只在历史探针已注册且首稿两支都复写原表达式时触发，逐次记录旧版本、两种候选和复验的结果。上游目标和旧测试单独判分。

第二条命令在普通 HTTP Search 已经装满的 256 token 里只移除测试说明，并用等长占位补齐。两组各用三种输出配额，分别为 256＋256、384＋128 和一次 512，第二轮倒序。行级字段 `final_complete`、`edit_status`、`passed` 分别追踪交付 JSON、可应用补丁与通过测试。判分后才在父版单独测量测试样本的正反比较结果。

### 用旧测试的参数追踪第二个文件

沿用 `ROUND10` 内上一轮冻结的 bidict 输入和相同 Ollama 模型，`ROUND12` 用于保存新计划、逐轮回答缓存。运行下列命令。

~~~text
python -m benchmarks.coding.dispatch_trials ROUND10 ROUND12 benchmarks/results/public-dispatch-read.json
~~~

从普通 Search 交付的测试引文取节点，运行父版全部参数，把经过核对的分派回执送入 Add，再从同一服务 Search。给模型的历史文字固定为上一轮的 256 token。源码补读的 256 token 分别放占位、第二实现、其实测辅助方法或推断出的其他调用分支。对每种源码输入，用一次 512 token 分别生成普通行区间补丁和按完整语句定位的补丁，共两轮。后者的格式说明与前者不同，实际输入和输出 token 均记在逐题结果中。

`inputs.read` 保留真实原文与选择依据，`postsolve_hunks` 标出每种源码窗口与上游改动是否相交。对交付的补丁另跑所引用的父版测试，结果见 `cited_parent_cases`。每行的 `recovered`、`regressed` 是同一上游测试版本在干净父版与候选补丁上的逐参数结果差异。

### 在冻结草稿上复验回滚保护

沿用第十轮的 `ROUND10/sources/bidict`、`ROUND10/plans` 和第十二轮的 `ROUND12/answers`。运行器从保存的原始回复重建补丁，对照上一轮的逐字 diff，在隔离目录重放。使用本地依赖和旧的模型回复，运行时无需模型服务。

~~~text
python -m benchmarks.coding.rollback_trials ROUND10 ROUND12 ROUND13 benchmarks/results/public-rollback-guard.json
~~~

`ROUND13/samples/<sample>.json` 保存每个版本的成功、晚失败两个分支，以及写前、写后、撤销后的原始状态。`rows` 中的 `lost`、`gained` 比较父版检查，`regressed`、`recovered` 比较独立目标用例。每个候选的 `local_probe_ms` 记录两次独立检查各自的耗时。复测提交 `26cf754` 只用于正控和独立测试。

### 用真实失败样例纠错一次

准备 pytoolz/toolz 的 Git 克隆（含 `d2eba037` 及 `a69f8a5c` 的父提交），启动上述冻结的本地 Ollama 模型，并设置 `DMSA_BENCH_MODEL=dmsa-eval-qwen3:4b`。模型内容指纹必须匹配。两个位置参数分别是克隆目录和保存输入、回答缓存的实验目录。

~~~text
python -m benchmarks.coding.sequence_retry_trials ROUND14/sources/toolz ROUND14 benchmarks/results/public-sequence-retry.json
~~~

首稿和纠错各限 256 输出 token。普通与带证据的第二稿共享首稿和可编辑源码，各编辑格式内的完整输入按模型词表填到相同长度，同时核对服务端实际输入数。首稿成功时各策略复用它。报告记录独立目标、父版同模块所有测试、历史检查、拒绝的实际补丁，以及整次策略的输出 token。判断退步时以父版本来能通过的同名用例为准。

### 单独检验旧断言对第二稿的影响

复用第十四轮的回答缓存可保证首稿逐字相同。加入 `--preserve` 后，单语句实验增加第三组。三组完整提示按实际模型词表等长填充，共用 256 token 的各次输出上限。

~~~text
python -m benchmarks.coding.sequence_retry_trials ROUND14/sources/toolz ROUND15 benchmarks/results/public-preservation-retry.json --preserve --answer-cache ROUND14/answers
~~~

### 适用性开关的留出对照

本轮在合成用例开发适用性规则。沿用已有公开留出清单中的 Click、Marshmallow 和
Tenacity 共四道题，每题使用相关历史和混入干扰历史两种条件。模型与父版本固定，
每组只切换 `SearchPolicy.applicability`。模型以 512 个输出 token 为上限，
记忆内容上限为 256 token，现有窗口的分隔与填充使最终记忆段均为 257 token。
判题独立执行上游目标测试和父版通过的旧测试，解题器不可见目标测试。

```powershell
$env:DMSA_BENCH_MODEL = 'dmsa-eval-qwen3:4b'
..\.experiments\code-round4-confirm\venv\Scripts\python.exe -m benchmarks.coding.applicability_trials ..\.experiments\code-round4-confirm benchmarks/results/public-applicability-holdout.json ..\.experiments\code-applicability\answers --sources ..\.experiments\code-cycle2\sources
```

冻结输入和逐题结果见 [评测清单](../results/public-applicability-holdout.plan.json)
及 [配对结果](../results/public-applicability-holdout.json)。两组均为 0/8，
所有既有检查通过，救回和带坏均为 0。8 对送达模型的记忆文本、提示 token 与
输出 token 均相同。两组各统计到 1 次干扰来源进入上下文，以及累计 21 个
标为相关的历史请求未进入提示。这些是历史来源可见性指标，只能定位召回或
截断问题。Search 中位耗时为 26.53 ms 和 31.22 ms，未重复计时估计方差。
该批公开题沿用既有历史素材，没有证明适用性规则带来净收益，默认策略保留。

### 用旧测试实际失败定位纠错

使用第十四轮的 toolz 克隆和回答缓存，以及第十五轮的冻结计划。启动同一冻结模型后运行以下命令。

~~~text
python -m benchmarks.coding.regression_retry_trials ROUND14/sources/toolz ROUND15 ROUND16 benchmarks/results/public-regression-retry.json
~~~

三组共用第十五轮的一份可运行草稿，各有一次 256 token 的纠错机会。额外的语法树候选沿用同一草稿与原行，单独报告是否通过同一裁判。

### 新仓库独立配对

准备 `goal-independent/sources/markupsafe` 和 `goal-independent/sources/itsdangerous` 完整 Git 克隆，以及前文固定的本地 4B 模型，设置 `DMSA_BENCH_MODEL=dmsa-eval-qwen3:4b`。先冻结输入，再运行可断点续跑的配对。

~~~text
python -m benchmarks.coding.independent_cohort GOAL
python -m benchmarks.coding.independent_trials GOAL benchmarks/results/independent-cohort.json
~~~

### 真实仓干扰语料挖矿

`real_repo_noise.py` 从 lab 真实仓 git 历史挖三类干扰配对（同名异义跨文件同名
函数 / 过时版本同函数旧实现 / 相反条件被翻转的 `.py` 条件行），干扰原样挖出、
不带取代与条件标记，与合成版 `targeted_noise.py` 同口径测检索侧误导率；配对
消息以首个差异行为中心开窗保证单切片。HEAD 不可用的仓跳过并记录原因。

~~~text
python -m benchmarks.coding.real_repo_noise LAB --out benchmarks/results/real-repo-noise-1208.json
~~~

### 独立确认集扩样

`independent_expand.py` 在 `independent_cohort` 冻结计划之外按批次扩样：
候选只取测试目录相关的公开提交标题（fix / feature 正则，逆时间序，排除
merge / release 类），逐个用父版跑目标测试（须失败）+ 任务版跑（须通过）
双向标定，全部 `base=1, gold=0` 才算 ready。历史须同时存在词面重叠
（相关）与零重叠（噪声）祖先组才能入计划。每批写**新的**计划文件，
既有冻结计划文件不动；`freeze` 幂等，已存在文件内容不一致即报
`DMSAError`。筛选失败逐条记 `screening`（含 `infra: <ExcName>` 等）。

~~~text
python -m benchmarks.coding.independent_expand --repo NAME=PATH ... --quota N --out independent-plan-ext-1208-bN.json
~~~

2026-12-08 六批（b1–b6）扩样后，按 `(repo, revision)` 去重并上并
旧计划（`independent-plan.json` + `cattrs-plan.json`），共 **67 配对**
（134 条 × 噪声条件），子项分布 dev/bug 16、dev/feature 18、
holdout/bug 17、holdout/feature 16，覆盖 9 仓。零产出仓：toolz、
sortedcontainers、bidict。子项计数口径为去重后的任务数；
b5 ⊃ b4 ⊃ b1（boltons）、b6 ⊃ b4 ⊃ b1（humanize）为确定性前缀，
读全量时以配额最深的文件为准即可。

### 真实历史语料的开关配对回放

`switch_replay_real.py` 用冻结计划里的真实提交历史轮次作检索语料
（查询 = 真实提交标题，金标 = 相关轮次切片），对七个 SearchPolicy
开关做单变量配对回放，为默认值提供真实语料证据；`official_score`
恒为 null，测的是检索侧代理指标。

~~~text
python -m benchmarks.coding.switch_replay_real --plan independent-plan.json ... --out benchmarks/results/switch-replay-real-1208.json
~~~

`structure_replay_probe.py` 在同一语料上消融 AST 结构边（calls/flows/imports）：
同库先测边在场、删边复测，交叉默认 / `relation_window=3` 两臂，给出 AST 路径
的检索侧边际影响（实测该语料可删边为 0，见 runbook）。

~~~text
python -m benchmarks.coding.structure_replay_probe --plan independent-plan.json ... --out benchmarks/results/structure-replay-probe-1208.json
~~~

`ann_vs_exact.py` 对照稠密 ANN 与 SQLite 精确扫描并测 10k/100k/1M 切片
P95；`--qdrant-url http://127.0.0.1:<port>` 走 Qdrant 服务端模式（大集合
local 文件模式入库超线性劣化，1M 档两次 2 小时超时，见 runbook；地址写
`127.0.0.1` 字面量并配 `NO_PROXY='*'`），缺省仍为本地文件模式。

~~~text
python -m benchmarks.coding.ann_vs_exact --sizes 10000,100000,1000000 --qdrant-url http://127.0.0.1:42817 --out benchmarks/results/ann-vs-exact-server-1208.json
~~~

### 编辑表示配对实测与 gold 可表达性 oracle

`search_replace.py` 实现 SEARCH/REPLACE 原文编辑协议：自由文本三标记块、SEARCH 唯一匹配
限定已展示行、翻译为行区间编辑；与语句菜单 / 函数契约互斥。SEARCH 侧容错阶梯（原样 → 剥
「N|」行号前缀 → 剥行尾字面量 `\n` → 剥一层 `\"`/`\'` 引号转义，累积）+ 恒定缩进平移命中
（替换行同量回锚），每档由唯一落位校验把关，整块落不上时剪纯上下文（两侧相同的未命中行）
只留精确核心；REPLACE 侧独立择优，按落地后整文件 `compile` 在「原样 / 剥行尾 \n / 再剥
引号转义」间取值。

`edit_surface_oracle.py` 是确定性的可表达性上限判定（不耗模型预算）：真修复的行区间 /
插入锚点是否落在「只编辑展示行」表面内，测试文件改动单独计数排除。`edit_surface_trials.py`
提供 oracle / run 两种模式：run 模式注册 sr 与 statement 双臂，按 (project, task, noise)
配对既有 out1024 基线（`--pair`），逐行落盘、可断点续跑；模型指纹与冻结计划指纹不匹配即拒跑。

~~~text
python -m benchmarks.coding.edit_surface_trials oracle <pilot> <confirm> <实验目录> --output benchmarks/results/edit-surface-oracle-1212.json
python -m benchmarks.coding.edit_surface_trials run <pilot> <confirm> <实验目录> --output benchmarks/results/edit-surface-1212-32b.json --arms sr,statement --pair benchmarks/results/budget-ablation-1212-32b-out1024.json
~~~

`generation_cache` 的自由文本请求（`schema=None`）不带 `format` 键；单请求超时
`ATTEMPT_TIMEOUT = 1200`（32B 慢档实测需要），网络失败可重试且不写 `known-failures.json`。
