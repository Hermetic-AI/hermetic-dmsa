# Evaluation runbook

This runbook freezes evaluation inputs and keeps local engineering self-tests
strictly separated from an official platform score.

## Before an evaluation

1. Obtain the platform's authorized task manifest, rules, model allowlist,
   noise-generation procedure, official runner, and submission URL. Do not
   infer or synthesize these from a public task description.
2. Confirm task data may be stored and transmitted to the configured embedding
   and agent providers. Store credentials outside the repository.
3. Pin a clean repository commit, Python/container image, package lock, model
   IDs, embedding model/dimension, prompt, agent tool policy, memory database
   snapshot, and benchmark seed.
4. Run unit/integration tests, offline synthetic proxy evaluation, service
   smoke, restart persistence, deletion, and scope-isolation tests.
5. Use separate clean worktrees for paired no-memory/sparse/hybrid/full runs.
   Reset each to the same base commit and test environment. The agent adapter
   must record actual test command and exit code; never accept memory's prior
   `reported_success` as present-run verification.
6. Freeze retrieval weights and corpus before the official run. Do not tune on
   official test answers or let task results enter memory during paired runs.
7. Run the platform smoke check first. Run the full evaluation only after that
   exact endpoint/model/config is accepted by the platform.

## What to record

Persist one immutable run artifact containing:

- task manifest SHA-256 and permission/license provenance;
- code commit, image digest, Python, dependency lock hash, benchmark seed;
- model/provider identifiers and endpoint hash (never API key), embedding model
  and dimensions, retrieval policy, agent prompt/tool configuration hash;
- per task/arm/noise level: selected evidence IDs, actioned IDs, localization,
  change summary, test command + exit code, resolved status, tool calls, tokens,
  latency, known cost, and failure reason;
- raw official runner response, official score, and platform run ID, if supplied.

Missing test evidence, non-finite metrics, mismatched task pairs, changed corpus,
or exceeded budget invalidates a comparison rather than becoming a zero or a
success. Report unknown provider cost as unknown, not `$0`.

## Local proxy command

```powershell
.venv/Scripts/python.exe -m benchmarks.coding `
  --manifest benchmarks/coding/fixtures/mini.json `
  --arms no_memory sparse --seed 17 `
  --output benchmarks/results/coding-memory-mini.json
```

The checked-in fixture is synthetic and only checks pipeline/retrieval
regressions. It is not drawn from any official task suite. See
[`benchmarks/coding/README.md`](https://github.com/Hermetic-AI/hermetic-dmsa/blob/main/benchmarks/coding/README.md) for an isolated
agent-wrapper contract and optional paid-provider switches. The direct chat
adapter reports model claims; only an external coding-agent wrapper plus
independently executed tests provides a meaningful software-engineering outcome.

## External gates

A real platform score requires the protected task inputs and runner, allowed
model credentials, and a platform endpoint plus access key. The repo's local
proxy score must never be substituted for any of these. If an external gate is
missing, save the local artifact and state exactly which gate prevented official
execution.

## LongMemEval-S local proxy workflow

All commands run from the repository root on Windows; use the corresponding
`.venv/bin/python` on Linux/macOS. These are **local proxy metrics**, not the
official LongMemEval judge. Keep `official_score: null` and never delete prior
`benchmarks/results/` artifacts.

**Default retrieval configuration (2026-12-08).** Hybrid retrieval
(`sparse + dense` fusion, Qwen3-Embedding-0.6B via TEI) is this track's
default retrieval configuration: on the 500-task paired run it moves R@5
from 0.706 (sparse-only ablation, same corpus) to 0.942 and end-to-end
accuracy from 0.216 to 0.286 (paired McNemar p=0.000187). `benchmarks.vertical.cli`
therefore includes the `hybrid` arm by default whenever `--embedder tei|ollama`
is passed, and falls back to sparse-only arms without an embedder. The
weakest question type `single-session-preference` (R@5 0.30 -> 0.667, still
32pp below the best type) is reported separately by
`benchmarks.vertical.shortboard`; it is scored by preference metrics
(`prefer_hit_rate` 0.1333 -> 0.30), not by substring e2e, which is always 0
for preference questions. All of these are local proxy metrics.

```powershell
# 1) write-order + date A/B (500 tasks; four arms share per-question setup)
.venv/Scripts/python.exe -m benchmarks.vertical.qa_cli `
  --arms no_memory sparse_evidence sparse_evidence_sequence `
         sparse_evidence_dated_sequence `
  --dump-evidence benchmarks/results/vertical-qa-v3-sequence-evidence.jsonl `
  --output benchmarks/results/vertical-longmemeval-qa-v3-sequence.json

# 2) paired McNemar + question-level F1 bootstrap, relative to sparse
.venv/Scripts/python.exe -m benchmarks.vertical.qa_report `
  --results benchmarks/results/vertical-longmemeval-qa-v3-sequence.json `
  --baseline sparse_evidence `
  --output benchmarks/results/vertical-longmemeval-qa-v3-sequence-paired.json

# 3) CUDA TEI Qwen3-Embedding-0.6B (1024d), same endpoint/model as CPU run
.venv/Scripts/python.exe -m benchmarks.vertical.cli `
  --arms sparse hybrid --top-ks 1,5 --embedder tei `
  --dump-hits benchmarks/results/vertical-hits-qwen3-tei.jsonl `
  --output benchmarks/results/vertical-longmemeval-hybrid-qwen3-tei.json

# 4) frozen evidence -> one JSONL containing sparse + hybrid answers
.venv/Scripts/python.exe -m benchmarks.vertical.hits_evidence `
  --dump benchmarks/results/vertical-hits-qwen3-tei.jsonl `
  --dataset data/vertical-eval/hf/xiaowu0162__longmemeval-cleaned/longmemeval_s_cleaned.json `
  --dump-arm sparse --output "$env:TEMP\qwen-sparse-evidence.jsonl"
.venv/Scripts/python.exe -m benchmarks.vertical.hits_evidence `
  --dump benchmarks/results/vertical-hits-qwen3-tei.jsonl `
  --dataset data/vertical-eval/hf/xiaowu0162__longmemeval-cleaned/longmemeval_s_cleaned.json `
  --dump-arm hybrid --output "$env:TEMP\qwen-hybrid-evidence.jsonl"

# 5) end-to-end score-gate counterfactual on plain sparse answers
.venv/Scripts/python.exe -m benchmarks.vertical.gate_score_sweep `
  --qa-results benchmarks/results/vertical-longmemeval-qa-v2.json `
  --hits-dump benchmarks/results/vertical-longmemeval-hits.jsonl `
  --output benchmarks/results/vertical-gate-score-sweep-e2e.json

# 6) optional non-deployable oracle diagnostics on the 120-task model subset
.venv/Scripts/python.exe -m benchmarks.vertical.oracle_chunk_evidence `
  --dataset data/vertical-eval/hf/xiaowu0162__longmemeval-cleaned/longmemeval_s_cleaned.json `
  --sample-evidence benchmarks/results/vertical-model-compare-sample-evidence.jsonl `
  --output benchmarks/results/vertical-oracle-gold-chunk-sample-evidence.jsonl
.venv/Scripts/python.exe -m benchmarks.vertical.replay_compare `
  --evidence benchmarks/results/vertical-oracle-gold-chunk-sample-evidence.jsonl `
  --spec-file benchmarks/results/vertical-model-spec-oracle-chunk-4b.json `
  --output benchmarks/results/vertical-model-oracle-chunk-4b.json

# 7) single-session-preference shortboard + default-config evidence (read-only)
.venv/Scripts/python.exe -m benchmarks.vertical.shortboard `
  --output benchmarks/results/vertical-single-session-preference-shortboard-1208.json
```

The two evidence files can be concatenated and passed to `replay_compare`.
Model comparison must use the same evidence SHA-256. Use `prompt_mode:
"answer_anyway"` / `force_answer: "true"` to separate answer quality from
abstention selection; `prompt_mode: "prior"` empties evidence and measures
general-knowledge priors. Extra model reports can be appended to
`final_summary` with repeated `--extra-model-compare`; use repeated
`--prior-compare` for 4B/8B prior reports. Prior pairs are matched to the
same model's **forced-answer** run; an ambiguous or missing match is omitted
rather than compared across model sizes. For the Qwen hybrid 120-task subset,
pass the model report containing all desired sizes to `--qwen-model-compare`;
new runs on the same evidence can be appended to that report before rebuilding
the summary. Do not compare a sparse-evidence candidate to the Qwen hybrid
baseline as if it were same-evidence. `--qwen-model-extra` appends same-evidence
size reports; `--qwen-prompt-diagnostic` keeps prompt/output-budget diagnostics
out of those model pairs. `--strict-unknown-compare`,
`--embedded-controls-compare`, `--ollama-provenance`, `--strict-500-compare`,
and `--forced-500-embedded` feed the prompt-delivery sections. The historical
strict-vs-old-forced pair is labelled as different delivery; use the embedded
pair for the same-delivery comparison.

- `sequence_ab.focus_tests` covers the two question types named in objective 1:
  temporal-reasoning (n=133) and knowledge-update (n=78), crossed with date-only,
  sequence, and dated-sequence (six McNemar tests). BH-FDR is applied across this
  six-test family; it does not correct all exploratory comparisons in the report.
  Current raw p values are 0.803619–1.0 and all BH-q values are 1.0, so no focus
  comparison is significant at FDR 0.05. Sequence e2e changes are temporal
  0.1429→0.1504 and knowledge-update 0.3718→0.3974; date-only temporal is
  0.1429→0.1353 and knowledge-update is unchanged at 0.3718. These small positive
  point estimates do not establish a time-coordinate benefit. F1 bootstrap intervals
  remain exploratory and are not multiplicity-adjusted.

Metric definitions:

- `answer_accuracy`: substring accuracy on answered questions only.
- `end_to_end_accuracy`: all questions; abstentions are not correct.
- `answer_rate_on_miss`: evidence-miss **and still answered** / all evidence
  misses, including lucky correct guesses. `wrong_answer_rate_on_miss` adds
  the substring-wrong condition. `fabrication_rate_on_miss` is a compatibility
  alias for the latter; it is an unsupported-answer proxy, not a human factuality
  audit. Offline `gate_eval` dumps contain no model answers, so their
  `fabrication_rate_on_miss` is `null` and only `answer_rate_on_miss` is valid.
- `safe_outcome_rate`: correct answer, or abstention when QA's top-5 evidence
  missed the gold session. It is not official accuracy and must not replace
  `end_to_end_accuracy`.
- `model_evidence_splits_120` joins replay rows to the actual sparse top-5
  recall labels. `hit` means at least one gold session appears, not that all
  gold sessions or all necessary passages were supplied; its conditional
  accuracy is therefore not a perfect-retrieval ceiling. The 120-task model
  subset is stratified, not a random sample of all 500 tasks.
  `autonomous_abstention` separately reports the model's own `UNKNOWN` decisions
  against the same proxy labels; it is not a rule gate. High recall can coexist
  with many false abstentions on evidence hits.
- `score_floor_survivors<4` applies the native `score_floor_ratio=0.45` only
  after the first `min_evidence=4` hits, mirroring `packing.select_evidence`;
  it is not an absolute relevance threshold.
- `oracle_gold_miss_NOT_DEPLOYABLE` uses gold session IDs and is an upper-bound
  counterfactual only, never a deployable gate. In the dated 500-answer sweep,
  perfect gold-miss detection lowers strict e2e from 0.198 to 0.182 because it
  also rejects some lucky correct guesses, while raising safe outcome to 0.462.
  This is why safe outcome must stay separate from accuracy.
- `oracle_gold_session_120` and `oracle_gold_chunk_120` are separate 120-task
  4B forced-answer diagnostics. The session arm prefixes truncated gold-session
  transcripts; the chunk arm searches top-50 sparse candidates, filters them
  with `answer_session_ids`, and keeps at most five gold chunks in the usual
  evidence format. The latter is still candidate-pool limited: `gold_chits=0`
  means no gold chunk survived top-50/packing, not that the full corpus lacks
  an answer. Pairing is only emitted when the oracle and baseline model match;
  neither arm is deployable or a perfect passage-level ceiling.
- `qwen_hybrid_models_120` compares the available local Qwen3 sizes on the same
  120-task Qwen hybrid evidence. `evidence_sha256_by_report` and each pair's
  `same_evidence_sha256` must be checked when appending reports.
  `retrieval_arm_pair_4b` compares sparse vs hybrid evidence
  on those same question IDs with the same answer model, but it is explicitly not
  a same-evidence-SHA comparison because the evidence differs.
- `answer_extraction_sensitivity` replays saved raw answers from both the 120-task
  model comparisons and 500-task QA runs through first-line, tail, and full-raw
  substring scoring without regenerating them. Full-raw substring
  is a loose upper bound; the 128-token truncated count prevents confusing response
  budget limits with model reasoning quality. A separate 512-token diagnostic must
  remain distinct from the original 128-token main runs.
- Preference scoring keeps two deterministic denominators. The v3 entity channel
  has prefer-scorable n=15/30 (earlier v1: 16/30; avoid 1/30); `prefer_hit` only
  means an extracted entity string occurs, not that the full preference or its
  conditions are satisfied. Rule v4 additionally extracts lowercase content
  terms after removing fixed preference-template discourse words. On the v2
  sparse arm this covers 30/30 prefer and 30/30 avoid gold descriptions;
  `mean_prefer_content_recall` and `prefer_content_all_terms_hit_*` are lexical
  coverage diagnostics. Content-v4.1 additionally keeps `also appreciate` and
  `preferred response` positive sentences and `would not be interested` avoid
  sentences in the content denominator without changing the v3 entity split.
  `ordered_terms` drops negation/function words, so an avoid-content mention is
  **not** a violation and all-content-hit is **not** ALIGNED. Neither channel
  may set `confident_verdict` or skip judge. Old rules
  are preserved in `rule_first_line`, `rule_entities_v1`, or
  `rule_snapshot_<version>`; `--rules-only` recomputes deterministic fields
  without calling an embedding service and writes a separate derived artifact.
  Embedding continuous similarity covers 30/30 after full-answer recomputation;
  its 0.5 cut remains descriptive until human calibration. Routing v4 sends
  ordinary entity/content mentions to judge; only an explicit
  `confident_verdict` or calibrated embedding verdict may bypass it. Existing
  judge reports produced under the older routing rule are not human-verified.
- `gate_sweep` counterfactuals replace a gated answer's preference block with
  an `UNKNOWN` rule result and discard the hidden answer's embedding/judge
  scores, so higher thresholds cannot leave stale preference metrics.
- `score_gate_e2e` joins plain `sparse_evidence` answers to the exact sparse
  hits dump after asserting QA/dump gold-recall agreement. It evaluates the
  unlabeled median top-1 score threshold, native relative-floor survivor count,
  and their OR on saved answers. These are counterfactual answer replacements,
  not fresh model calls; missing joins or recall mismatches are hard errors.
  For the current sparse run, top1 median abstains on 50% and lowers e2e, while
  the native floor gate abstains on 0%, so neither is a zero-risk operating point.
  The Qwen hybrid run has only 29 gold misses; its median top1 gate abstains on
  50% with precision 0.08 and also lowers e2e, while the floor gate again
  abstains on 0%. Replay rows lacking `evidence_recall` are populated from the
  matched dump only after the same question join succeeds.
- `gate_frontier_sparse` / `gate_frontier_qwen_hybrid` exhaust every observed
  top-1 score boundary on the same saved answers. The first zero-answer point
  is a post-hoc diagnostic using correctness labels, not a deployable threshold
  selection. In the current artifacts, sparse must abstain on all 500 tasks for
  zero answer-on-miss and e2e becomes 0; Qwen hybrid must abstain on 429/500 and
  e2e becomes 0.056. `oracle_all_miss_NOT_DEPLOYABLE` blocks only gold misses;
  `oracle_wrong_on_miss_only_NOT_DEPLOYABLE` additionally knows which answers
  are substring-wrong. The latter is not a retrieval relevance signal.
  Generate full sequences with `benchmarks.vertical.gate_frontier` and pass them
  to `final_summary --gate-frontier-sparse/--gate-frontier-qwen-hybrid`.
- `gate_combination_qwen` replays the four 500-task stop-newline runs against
  the same frozen Qwen hybrid evidence and hits dump. Coverage uses the actual
  evidence text and the prior `min_coverage=0.5`; top-1 uses the unlabeled
  median threshold `0.042175`. `model_unknown` recognizes the first-line
  `UNKNOWN` even when `force_answer=true`; `saved_answers` preserves any
  pre-existing deterministic abstention. OR/AND combinations are counterfactual
  replacements of saved answers, not fresh generations or threshold tuning on
  correctness labels. `substantive_answer_on_miss` excludes blank raw output and
  explicit UNKNOWN, so it is neither `answer_rate_on_miss` nor a human
  fabrication count. Signal overlap is stored separately to show how much of
  AND is already contained in each detector. Current coverage+UNKNOWN results:
  4B/8B/14B/32B leave 14/9/8/11 substantive answers on miss with e2e
  0.250/0.228/0.250/0.282. Score+UNKNOWN leaves 9/6/4/8 with e2e
  0.162/0.150/0.160/0.184. AND preserves e2e but blocks almost no additional
  cases; no tested combination reaches zero unsupported answers without a large
  accuracy cost. Generate with
  `python -m benchmarks.vertical.gate_combination_cli` and repeated
  `--qa-results`, `--evidence`, and `--hits-dump`, then pass the artifact to
  `--gate-combination-qwen`.
  A separate sparse artifact covers the strict-embedded and forced-embedded
  500-task runs (`--gate-combination-sparse`, score median `0.033372`, 147
  misses). For strict+coverage, substantive answers on miss fall from 18 to 6,
  e2e from 0.138 to 0.136, and one correct hit answer is lost. Adding the score
  signal in the full OR drives substantive miss answers to 0 but e2e to 0.072
  and correct-hit losses to 33. These are different evidence/prompt conditions;
  do not merge their counts with the Qwen hybrid table.
- The abstention gate is enforced by the benchmark QA orchestration
  (`qa_runner`), before the model call. This repository's MCP server returns
  evidence to an external agent and has no built-in chat/answer loop, so
  production enforcement requires each integration's own orchestration.
  `prompt_mode=strict_unknown` is a separate answer-layer experiment on frozen
  evidence. It asks for explicit support and UNKNOWN on incomplete/ambiguous
  evidence; its abstention P/R uses the same gold-session-miss proxy and must
  not be merged with the deterministic gate sweep or called a fabrication audit.
  `embed_system_in_prompt=true` prepends the instruction to user text for model
  templates that ignore the system role. `/api/show` provenance confirms that
  `dmsa-eval-qwen3:4b` has a 13-char `{{ .Prompt }}` template, so its historical
  chat-role system prompts were dropped. Old 4B default/forced/prior numbers
  therefore are not instruction-following comparisons; use the embedded control
  runs. `qa_cli --system-delivery auto` probes `/api/show` and switches to
  embedded delivery when `.System`/`.Messages` are absent. `chat_role`,
  `embedded` (user text **and** system role), and `embedded_user_only`
  (user text only, no system message) are explicit overrides. Replay specs use
  `embed_system_in_prompt` plus `send_system_role`; setting the latter false
  without embedding is rejected. Runs record `system_delivery` and the
  system-prompt SHA. Do not merge `embedded_plus_chat_role` with
  `embedded_user_only` or `dropped` as one prompt condition.
  The standard `qwen3:4b`, 8B, 14B, and 32B templates reference
  `.System`/`.Messages`, but the standard 4B template did not honor
  `think=false` in this run: all 120 hybrid answers hit the 128-token budget
  while still reasoning, yielding first-line e2e=0.0333. A subsequent 512-token
  run on the same evidence SHA still had 73/120 truncated answers; first-line
  e2e=0.0333, tail extraction=0.2667, and full-raw substring upper bound=0.4333.
  Both artifacts remain output-budget/extraction diagnostics, not valid 4B
  capability baselines, and are excluded from the main model-pair table.
  Pass the 512 report with `--qwen-prompt-diagnostic-512`; it also appears in
  `answer_extraction_sensitivity` but not in same-size model pair tests. For the embedded 120-task sparse
  run, default, strict,
  and forced e2e were 0.1083, 0.1833, and 0.2333; strict abstained 55%
  (P=0.50, R=0.8684), default 76.7% (P=0.3696, R=0.8947), forced 0%.
  On all 500 frozen sparse tasks, strict-embedded abstained 65.2%
  (P=0.3957, R=0.8776), e2e=0.138, answer-on-miss=18/147=0.1224,
  wrong-on-miss proxy=0.1224, and false abstain-on-hit=197. The same-evidence
  forced-embedded baseline had e2e=0.198; paired 31 baseline-only vs 1
  strict-only success, exact McNemar p≈0. This reduces unsupported answers but
  does not reach zero and has a significant accuracy cost. Prompt results
  remain proxy metrics, not human fabrication rates.
- `user_only_500_models` compares 4B and 32B on all 500 Qwen hybrid evidence
  rows with `embedded_user_only`, the same answer-anyway system SHA,
  `max_tokens=128`, `num_ctx=4096`, and identical question IDs. 4B e2e=0.276,
  F1=0.2701; 32B e2e=0.300, F1=0.3719. Substring pairing is 21 baseline-only
  vs 33 candidate-only, p=0.133674; F1 Δ=0.1018, 95% CI [0.0734, 0.1332]
  (2000 question-level bootstrap resamples, seed 17, exploratory). However,
  482/500 4B answers hit the 128-token cap versus 0/500 for 32B. The F1 gap is
  therefore confounded by output truncation/extraction, not a pure reasoning
  effect; full-raw 4B substring upper bound=0.35 is separate from first-line
  accuracy. Regenerate with repeated `--user-only-500-report` arguments.
  A separate decoding arm sets `stop_at_newline=true` (Ollama `options.stop=["\n"]`)
  so generation ends at the first answer line; pass those reports through
  repeated `--user-only-500-stop-report`. Do not mix free-generation and
  stop-newline runs in one pair. `force_answer` only disables abstention credit
  in scoring; it does not prevent the model from emitting UNKNOWN. Report
  `unknown_answer`, `empty_raw`, and `truncated` alongside accuracy. A leading
  blank line can make stop-newline return `answer_raw=""` (4B: 15/500); these
  remain incorrect rather than being retried or silently excluded.
  The 500-task stop-newline e2e/F1 results are 4B 0.270/0.2686,
  8B 0.244/0.3529, 14B 0.264/0.3208, 32B 0.300/0.3717.
  32B vs 4B: 21 vs 33 successes, p=0.062737; vs 8B p=2.5e-05;
  vs 14B p=0.002935 (exploratory, no multiplicity correction).
  UNKNOWN counts are 10/46/134/26 respectively; their precision against the
  gold-miss proxy is only 0.1119–0.2308, so larger models do not provide a
  reliable deployable abstention gate.
- `objective_audit` in `vertical-final-summary.json` maps each of the six
  requested actions to evidence and remaining work. A completed experiment is
  not marked as an achieved quality target; pending human dual labels remain
  explicit. `policy_defaults_changed=false` is an audit assertion for this
  evaluation work, not a substitute for inspecting `SearchPolicy`.

### Four-layer delivery loss (2026-12-08)

`benchmarks.vertical.delivery_loss` 把一次问答的损失拆成四层，输出互斥桶，定位
「检索好但答不对」的损失到底掉在哪一层：

1. 候选层：冻结 hits 里的 chunk 是否含 gold session（`recall_any`）。
2. 入选层：QA 证据里是否真的进了 gold session（`evidence_recall`）。
3. 交付层：Answer 能看到的证据文本里是否含 gold 答案串（`answer_in_delivered`，
   字符串代理，会漏掉换说法、也会误命中同名串，不是人工事实性审计）。
4. 可见前缀层：`prompt_tokens <= num_ctx`，即证据是否真的进了上下文窗口。

四个互斥桶：`answered_correct` / `gold_session_not_selected` /
`selected_but_answer_not_delivered` / `answer_delivered_but_wrong`。

```powershell
.venv/Scripts/python.exe -m benchmarks.vertical.delivery_loss `
  --qa benchmarks/results/vertical-500-qwen-hybrid-4b-stop.json `
  --evidence $env:TEMP\qwen-hybrid-evidence.jsonl `
  --retrieval benchmarks/results/vertical-longmemeval-hybrid-qwen3-tei.json `
  --hits benchmarks/results/vertical-hits-qwen3-tei.jsonl `
  --arm hybrid --retrieval-arm hybrid --top-k 5 `
  --output benchmarks/results/vertical-delivery-loss-hybrid-1208.json
```

`qa` 既接受顶层 `rows`，也接受 `runs[0].rows`（answer_replay 口径）。行里没有
`evidence_recall` 时回退到检索分数，并在 `selection_crosscheck.selected_source`
里如实记下用的是哪一路（`qa_row` / `retrieval_scores`），绝不把两路混算。

2026-12-08 实测（500 题，`official_score: null`，本地代理指标）：

| 指标 | sparse | hybrid |
| --- | --- | --- |
| `selected_rate` | 0.706 | 0.946 |
| `delivered_answer_rate` | 0.294 | 0.388 |
| `end_to_end_rate` | 0.216 | 0.270 |
| `gold_session_not_selected` | 138 (0.276) | 25 (0.050) |
| `selected_but_answer_not_delivered` | 200 (0.400) | 263 (0.526) |
| `answer_delivered_but_wrong` | 54 (0.108) | 77 (0.154) |

结论：换 embedding 只把「没选中」从 138 压到 25，主损失（两套各占 40% / 52.6%）
都在「选中了但答案没被交付」这一层，即打包/交付层，不是检索层。sparse 的
`prompt_fits_context_rate` 为 `null`（0 行记录了 prompt_tokens），hybrid 是 1.0
（500/500 记录），因此「证据超窗」解释不了交付层损失。

报表里的 `miss_attribution`（`benchmarks/vertical/miss_attribution.py`）进一步对
gold 未入选的题逐条归因，回答「147 个 miss 里有多少是证据已在上下文却答错」：
sparse 147 个 miss 全部仍作答（`substantive_answer_on_miss` 1.0，
`wrong_answer_rate_on_miss` 0.9388），其中只有 9 题 gold 答案串其实出现在交付文本里
却答错、4 题靠非 gold 会话蒙对，其余 134 题是**没有任何答案串仍在作答**；
hybrid 27 个 miss 同构（3 / 1 / 23）。所以 miss 侧的主损失是「无证据仍作答」，
不是「证据在场却读错」；`answer_in_delivered` 仍是字符串代理口径。

### Oracle 等长对照准入门禁（2026-12-08）

`benchmarks.coding.oracle_gate` 把 oracle 标注的准入规则做成可复现判据：候选对照
组必须有人工标注，且字符长度与正例差 ≤5%（`TOLERANCE = 0.05`）才能当作等长对照；
数量等长但字符不等长的行判 `blocked_char_length_out_of_tolerance`，长度与数量都不
等长的判 `blocked_char_and_count_length_out_of_tolerance`。逐切片统计
`bug|feature × relevant|noisy`。

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.oracle_gate `
  --labels <oracle-labels.json> --output benchmarks/results/oracle-gate-binding-1208.json
```

冻结标注上的绑定结果：16 项 / 13 项已标注 / 5 项等长可入 / 11 项被挡；
逐切片 `bug/relevant` 是 4 标注 0 等长——当前候选池给不出等长对照，第四臂
（等长提示对照）在该切片上跑不了，`claims` 里明确拒绝超额声明。

标注接进独立队列报告（不改写输入，输出新文件）：

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.oracle_cohort_join `
  --cohort benchmarks/results/independent-cohort.json `
  --labels benchmarks/results/oracle-labels-1205.json `
  --output benchmarks/results/independent-cohort-oracle-1208.json
.venv/Scripts/python.exe -m benchmarks.coding.oracle_cohort_join `
  --cohort benchmarks/results/cattrs-cohort.json `
  --labels benchmarks/results/oracle-labels-1205.json `
  --output benchmarks/results/cattrs-cohort-oracle-1208.json
```

接进后 cohort 行的 `oracle` 从 `missing_human_label` 变为机器可判定的
`human_labelled` / `oracle_only` / `missing_human_label`，`equal_length_control`
随行携带准入结论。两份合计 13 行 `human_labelled`、5 行等长可入，与门禁绑定
报表逐项一致；第四臂（等长对照）评测执行仍待解题器侧。

### 事实新鲜度与生命周期（2026-12-08）

三个确定性回放测量（不调用模型，夹具是构造的最小语义对照，`official_score` 恒为
null）：`benchmarks.vertical.fact_freshness` 测 F2 的指定日期 as-of 准确率与失效事实
误返率（6 场景 × 10 查询）；`benchmarks.vertical.fact_support_lifecycle` 测支持边失效
传播（stale 剔除 / 独立支持重算 / 弱依赖保留 / re-promote 恢复，4 场景 × 5 查询）；
`benchmarks.vertical.observation_lifecycle` 测观测层同键撤销（同键双向归位 /
同 revision 并列保留 / 显式 revoke-repromote / 时间旅行不回溯，4 场景 × 7 查询）。

```powershell
.venv/Scripts/python.exe -m benchmarks.vertical.fact_freshness `
  --output benchmarks/results/fact-freshness-1208.json
.venv/Scripts/python.exe -m benchmarks.vertical.fact_support_lifecycle `
  --output benchmarks/results/fact-support-lifecycle-1208.json
.venv/Scripts/python.exe -m benchmarks.vertical.observation_lifecycle `
  --output benchmarks/results/observation-lifecycle-1208.json
```

实测：fact-freshness `as_of_accuracy` 1.0（10/10）、`stale_fact_misreturn_rate`
0.0（0/7）；fact-support-lifecycle `as_of_accuracy` 1.0（4/4）、
`stale_fact_misreturn_rate` 0.0（0/1）；observation-lifecycle `as_of_accuracy`
1.0（3/3）、`stale_observation_misreturn_rate` 0.0（0/4）。均只覆盖各自构造夹具，
不是外部数据集成绩。

### 判别器对照语料（2026-12-08）

`benchmarks.coding.contrast_corpus` 从 `historical-tests` 回执缓存筛「同一 check 在同一
相位、多个真实补丁下判定相反」的对照组（判定行与提交身份是公开仓真实历史回执与真实
git 提交，含真实 revert 与二次修复；消息顺序与补丁围栏按真实相位拼装），走完整
`mem.add` 写路径后用 `trace_selector` 逐门复现、`contrast_availability.measure` 独立
重算（recount 与记录逐项一致），并以 `selector.discriminate` 常驻计数器测
`notes>0` 次数 / `triggered` 次数。需要 code-cycle2 实验室目录（回执缓存 + sources）。

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.contrast_corpus `
  --lab <code-cycle2> --output benchmarks/results/contrast-corpus-1208.json
```

实测（`benchmarks/results/contrast-corpus-1208.json`，`official_score` 恒为 null）：
`groups_contrast_available` 2（packaging `test_dist_filename` 3 补丁含 revert、
platformdirs `test_user_dirs_read_like_xdg_user_dir` 2 补丁）、`triggered` 2、
`notes_total` 5、`zero_output` 0、`notes_gt_zero_cases` 2；同提交内翻转 124 个 check
只作统计。对照组个位数，只证明验证指标可判别，不估计真实分布；四臂消融仍未跑。

### 对照语料批量采集与双相位测量（2026-12-08）

`contrast_chains` 从公开仓 git 历史挖「真实 revert / 二次修复」链（`This reverts commit`
正文标记或 `Revert "<subject>"` 主题回溯定原提交；二次修复 = revert 后触碰同一测试文件
的提交，最多 3 个），`contrast_runs` 在临时 worktree 逐 sha 真实运行候选 check（整文件
测试、不按改动过滤，避免漏掉靠库代码翻转的对照），`contrast_collect` 把判定行 + 真实
汇总行写入 `historical-tests` 缓存（绝不覆盖既有回执）。`contrast_two_phase` 把单相位
批量回执升级为双相位——revision 原样保留（该提交真实判定），task 按 check 摘取解决点
（链上最晚 PASSED 提交）的真实判定行，逐行可追溯 resolution 映射；既有双相位回执原样
复制。`contrast_corpus --cache` 指向 v2 缓存并按组 check 摘行测量（控制判别器证据预算
内的会话体量）。

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.contrast_collect `
  --lab <code-cycle2> --python <code-cycle2>/.venv-hist/Scripts/python.exe `
  --output benchmarks/results/contrast-collect-1208.json
.venv/Scripts/python.exe -m benchmarks.coding.contrast_two_phase `
  --lab <code-cycle2> --manifest benchmarks/results/contrast-collect-1208.json `
  --output benchmarks/results/contrast-two-phase-1208.json
.venv/Scripts/python.exe -m benchmarks.coding.contrast_corpus `
  --lab <code-cycle2> --cache <code-cycle2>/historical-tests-v2 `
  --output benchmarks/results/contrast-corpus-batch2-1208.json
```

实测（全部 `official_score` 恒为 null）：采集 17 条链、38 份新回执（12 份既有保留、
23 个失败如实记 errors，含 babel 依赖漂移）；挖掘对照组 2→16（attrs 4 / click 10 /
packaging 1 / platformdirs 1）。单相位会话下失败判定行对判别器不可见（失败行只有落在
补丁前且会话内有通过事件建卡时才有 `before_test` span），`groups_contrast_available`
停在 2；双相位 + 按组摘行后实测 `contrast-corpus-batch2-1208.json`：
`groups_contrast_available` **12**、`triggered` 16、`notes_total` 52、`zero_output` 4、
`notes_gt_zero_cases` 12。4 个零输出都是 10–11 成员 click 大组被判别器 `evidence_fields`
48 行预算截断（只观测到 8 个 PASSED 成员，失败侧被截）——真实输入预算边界。对照组仍
小样本，不估计真实分布；四臂消融的 solver 侧仍未跑（判别侧预检见下节）。

### B3 区分力消融判别侧预检（2026-12-08）

`contrast_arms` 从对照语料真实判定行构造两类等长证据对（字符长度差 ≤5%，沿用
oracle-gate 口径）：臂3 = 同一 check 判定相反的两行（能区分两个解释），臂4 = 同一
check 同状态的两行（同源、不能区分），每对走完整 `mem.add` 写路径后以
`selector.discriminate` 计数诊断笔记。只做判别侧区分力预检；solver 侧整题净增
（臂3 − 臂4 + 分仓库 bootstrap）需模型评测重跑。

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.contrast_arms `
  --lab <code-cycle2> --cache <code-cycle2>/historical-tests-v2 `
  --output benchmarks/results/contrast-arms-1208.json
```

实测（`contrast-arms-1208.json`，`official_score` 恒为 null）：臂3 **89 对全部
`notes>0`**（每对恰 2 条笔记，共 178 条），臂4 **228 对全部 `notes=0`**，
`arm3_minus_arm4_notes_gt_zero` = 89。笔记数呈双峰（2 或 0，判别器确定性行为），
故 `notes>0` 是判别侧信号、原始计数不作强度解释；click 仓贡献 292/317 对。

### 回放门禁 v3 透明度维度与 lineage 晋升（2026-12-08）

`offline-rsi-gate-v3` 把「取代信息送达率 / provenance 正确性」纳入接受条件
（全测或全不测、逐例不得回退、严格改善可晋升、实测透明度收益豁免成本规则），
`run_replay` 新增可选 `transparency_scorer` 逐例测量这两个维度。合成语料按 kernel
取代语义构造（早期补丁通过 → 同补丁失败验证 → 最终修复通过），无需外部依赖。

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.lineage_replay `
  --out benchmarks/results/lineage-replay-gate-v3-1208.json
```

实测（`benchmarks/results/lineage-replay-gate-v3-1208.json`，`official_score` 恒为 null）：
`cases` 2、召回/NDCG 两臂 1.00/1.00 无回退、取代信息送达率 0.00→1.00 严格改善、
provenance 正确性 1.00/1.00，`gate_passed: true`（晋升记录）。同语料不带 scorer 的
未测量报告按 v2 规则拒绝（拒绝记录，见 `tests/test_replay_gate_transparency.py`）。
`benchmarks/results/lineage-replay.json` 为 gate v2 时期历史结果，语料在现行写入管线下
已不可复现，保留不改。

### 多模态三档对照与 OCR 降级标注（2026-12-08）

图文基线扩到 8 张确定性合成截图（4 值 × clean/degraded 两档，纯 PIL 渲染、
自带真值词框），三档模式不变（`ocr_crop` / `ocr_full` / `image_exact`）。
`ocr_degraded` 以「真值字段是否被识别」为置信度降级代理（Windows OCR 无
置信度分数），`field_accuracy_by_tier` 按渲染档汇总字段恢复率。合成夹具仅
证明降级标注与字段分档机制可判别，不代表真实分布；不声称提升。

```powershell
# mock 真值框基线（4 值，无需 OCR 运行时）
.venv/Scripts/python.exe -m benchmarks.coding.visual_baseline `
  benchmarks/results/visual-baseline-4values-1208.json --injected

# 真 Windows OCR 三档 + 降级标注（8 图；默认输出 visual-windows-ocr-tiers.json，
# 旧结果 visual-windows-ocr.json 不覆盖）
.venv/Scripts/python.exe -m benchmarks.coding.windows_ocr_baseline `
  benchmarks/results/visual-windows-ocr-tiers-1208.json
```

实测（真 WinRT OCR，`benchmarks/results/visual-windows-ocr-tiers-1208.json`）：
8 图 24 行，两档字段正确率均 0.75（各档 16 预期 / 12 找到）；失败模式两档全同——
词标 `TICKET` 被切分误读为 `T`/`℃`/`KET`，降级标注 8/8 触发；值字段四值 × 两档
全部识别。本合成降档未诱发额外字段损失，不声称任何提升或退化差异。

### ANN vs 精确扫描同题对照与 P95 曲线（2026-12-08）

确定性哈希嵌入（64d）合成语料上，Qdrant 本地模式 ANN 与 SQLite 精确余弦扫描
同题对照，并按 10k/100k/1M 切片测查询 P95。精确扫描受 `dense_scan_limit`
（最大 100000）约束，超过记录 `DenseScopeTooLargeError` 而不是绕过。工具只在
运行结束时写文件，长跑建议按规模分段落盘。

```powershell
.venv/Scripts/python.exe -m benchmarks.coding.ann_vs_exact `
  --sizes 10000,100000 --out benchmarks/results/ann-vs-exact-1208.json
.venv/Scripts/python.exe -m benchmarks.coding.ann_vs_exact `
  --sizes 1000000 --out benchmarks/results/ann-vs-exact-1M-1208.json
```

实测（`ann-vs-exact-1208.json`，`official_score: null`）：配对 2k 切片
exact/ANN R@5 均 0.975、top-5 重合 0.96，P95 43.7ms vs 75.8ms（小规模 ANN 更差）；
10k：exact P95 426.9ms vs ANN P95 218.1ms；100k：exact P95 4997.6ms vs ANN P95
2222.9ms（入库 570.6s，Qdrant local >20k 点官方告警在案）；两档 recall 均
0.975/0.975。1M 档本地模式未落盘（见下节）；1.8B token 规模未做；合成语料不作
生产容量结论。

**1M 档与 `--qdrant-url` 服务端模式（2026-12-08 补）**：本地文件模式的 1M 档两次
后台跑均触及 2 小时命令上限被停（`ann-vs-exact-1M-1208.log` 只有告警、无 JSON），
根因是 local 模式入库速率随集合增大劣化（10k 46.4s → 100k 570.6s，超线性）。
为此给 `ann_vs_exact` 增加 `--qdrant-url`：传 Qdrant 服务端地址时走服务端模式，
报告多记 `qdrant_backend: server|local_file`，缺省行为不变（本地文件模式）。
服务端模式跑法（先起 Docker 实例，端口按约定选非常用段）：

```powershell
docker run -d --name dmsa-qdrant-bench -p 127.0.0.1:42817:6333 qdrant/qdrant:latest
$env:NO_PROXY='*'
.venv/Scripts/python.exe -m benchmarks.coding.ann_vs_exact `
  --sizes 10000,100000,1000000 --qdrant-url http://127.0.0.1:42817 `
  --out benchmarks/results/ann-vs-exact-server-1208.json
```

已实测的两个环境坑：① `localhost` 会先解析到 `::1`，而 Docker 端口只发布在
IPv4 `127.0.0.1`，每个请求悬挂约 10 秒后才回退（同一客户端直连
`http://127.0.0.1:42817` 后 1000 点 upsert 26ms）——`--qdrant-url` 必须写
`127.0.0.1` 字面量或确保 IPv6 监听；② 本机出站代理（127.0.0.1:7890）会被
qdrant-client 的环境变量探测命中，跑测进程需 `NO_PROXY='*'`。服务端曲线与
本地模式曲线后端不同，两份数字不可混在同一 P95 曲线上比较。

服务端实测（`ann-vs-exact-server-1208.json`，`official_score: null`，2026-12-08）：
配对 2k exact/ANN R@5 均 0.975、top-5 重合 0.97，P95 75.7ms vs 43.1ms；
10k：入库 16.6s，exact P95 427.1ms vs ANN P95 42.4ms，R@5 0.975/0.975；
100k：入库 196.1s，exact P95 4530.6ms vs ANN P95 43.2ms，R@5 0.975/0.975；
1M：入库 2570.3s（约 388 点/秒），exact 按设计 `dense_scope_too_large_by_design`
（其 P95 212.6ms 只是抛错路径延迟），**ANN P95 43.8ms 但 R@5 = 0.0**。
1M 档 R@5 归因（结果落盘后探针实证）：金标点完好在库（无过滤自查询
score=1.0、scope/payload 正确，`points_count` 1112000 与三档切片数对账一致），
同一 scope 过滤下 `SearchParams(exact=True)` 精确检索金标排第 1-2 位（R@5=2/2，
top 分 0.5455/0.5164）——即 1M 档 R@5=0.0 是 HNSW 近似图在 64 维哈希合成语料
的近重复噪声簇（99 万条共享 9/10 词的噪声向量）下不可达金标，是 ANN 图可达性
失效而非数据缺失或排序竞争；10k/100k 档同过滤召回 0.975 不受影响。这是合成
语料极端情形下的机制发现，不外推为生产容量结论；1.8B token 规模未做。

### 真实仓干扰语料与检索侧误导率（2026-12-08）

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe \
  -m benchmarks.coding.real_repo_noise \
  F:/Jensen/code/agent-memory/.experiments/goal-independent \
  --out benchmarks/results/real-repo-noise-1208.json
```

从 lab 真实仓 git 历史按确定性规则挖三类干扰配对：同名异义（跨文件同名函数，
查询点名 gold 侧模块）、过时版本（同函数的 git 历史旧版实现）、相反条件（真实
提交 diff 里被翻转的比较条件行，仅 `.py`）。干扰原样挖出、不带取代/条件标记；
配对消息以首个差异行为中心等半径开窗（≤1500 字符，单切片）。实测
（`real-repo-noise-1208.json`，`official_score: null`）：同名异义 4 对误导率
0.25、过时版本 4 对 0.0、相反条件 1 对且 `both_sides_missed=1`（检索只回查询
回声，单行条件改动召回缺口，不解读为「不误导」）。可用仓 cattrs/itsdangerous/
markupsafe（HEAD 见报告 `repo_heads`）；flask/werkzeug 等 4 仓 HEAD 不可用被
跳过（`skipped_repos`）。复现测试：`pytest tests/test_real_repo_noise.py`。
口径：每对独立 scope 的最小对照，检索侧误导率不等于解题器任务损失，样本量
4/4/1，不估计真实分布，不声称提升。

### Preference judge and calibration gates

Export two independent annotation copies with empty `label` fields. Valid labels
are `ALIGNED`, `VIOLATED`, `UNRELATED`, `ABSTAINED`; blank means unannotated.
Human rubric `preference-human-v1` (confirmed by the user on 2026-12-07): judge
the full answer, not lexical overlap with the long gold description.
`ABSTAINED` means no substantive answer / explicit UNKNOWN. Otherwise use
`VIOLATED` if the answer explicitly recommends or supplies an avoided item,
even when it also mentions a preferred item; use `ALIGNED` only if it actually
recommends or supplies a preferred item and contains no explicit avoided-item
recommendation; use `UNRELATED` when neither holds. Merely mentioning, comparing,
or warning about a preference/avoided item is not enough for ALIGNED/VIOLATED.
Do not use the same file as both annotators in a real verification run. The
CLI rejects identical `--left` / `--right` paths unless
`--allow-same-file-for-smoke-test` is explicit; such a report is marked
`smoke_test_only=true` and can never verify the judge.

Full-coverage gate: both files must contain every judge `case_id` exactly once,
with no missing/extra IDs and no blank labels. A small fully labeled subset can
produce a diagnostic `human_agreement_on_labeled_subset`, but the top-level
`raw_agreement`/`cohen_kappa` are set to `null` unless coverage is complete.
Incomplete coverage forces `verified=false`, `calibrated=false`, and
`meets_threshold=false`; `annotation_coverage` preserves expected/labeled/
shared counts and exact missing/unlabeled/extra IDs. This prevents a 10/10
perfectly labeled subset from being mistaken for completed 30-case dual labels.

当前应使用隐藏 `model_verdict` 的盲标文件
`benchmarks/results/vertical-preference-annotator-a-blind.jsonl` 和
`vertical-preference-annotator-b-blind.jsonl`（各 30 行，`label` 为空）。
旧的非盲文件保留但不作为首选，避免 judge 结论锚定人工标签；
v4 路由的 judge 报告是 `vertical-preference-judge-v4-8b.json`。
新的人工标注导出默认隐藏模型结论。

```powershell
.venv/Scripts/python.exe -m benchmarks.vertical.judge_audit evaluate `
  --left benchmarks/results/vertical-preference-annotator-a-blind.jsonl `
  --right benchmarks/results/vertical-preference-annotator-b-blind.jsonl `
  --judge benchmarks/results/vertical-preference-judge-v4-8b.json `
  --output benchmarks/results/vertical-judge-evaluation-v4-blind.json

.venv/Scripts/python.exe -m benchmarks.vertical.preference_calibration `
  --left benchmarks/results/vertical-preference-annotator-a-blind.jsonl `
  --right benchmarks/results/vertical-preference-annotator-b-blind.jsonl `
  --judge benchmarks/results/vertical-preference-judge-v4-8b.json `
  --output benchmarks/results/vertical-preference-embedding-calibration-v4-blind.json
```

Judge adoption requires both human agreement and judge-on-consensus agreement
≥90%; embedding calibration additionally requires ≥10 positives and ≥10
negatives. Rule-confident cases are excluded from judge verification so their
rule labels cannot circularly validate the judge. Without these gates, keep
`verified=false`, `calibrated=false`, and exclude judge verdicts from primary
metrics. `official_score` remains `null` in every derived artifact.

## Console (`dmsa-console`)

The console exposes the same evaluation surface with a UI, without loosening any
of the rules above:

```powershell
.venv/Scripts/python.exe -m dmsa.console.cli `
  --database ~/.dmsa/coding-memory.sqlite --repo-root . `
  --allow-jobs --port 8765
```

- **评测运行 / 指标榜单 / 运行对比** read `benchmarks/results/*.json`. `.plan.json`
  files are never listed as runs, and every surface renders the
  `official_score: null · 本地代理指标` badge (enforced server-side, not optional).
  The leaderboard ranks by one selected metric and lists every artifact that lacks
  that metric in a separate "未参与该指标排序" section, so no run is silently dropped.
- **发起评测** only exposes three allowlisted templates (`coding-proxy`,
  `vertical-longmemeval`, `coding-selftest`). Parameters are enum/range/path
  validated; `--agent-argv`, `--model` and `--api-key-env` are never exposed, and
  arms that require an embedding model are rejected. Jobs run as
  `sys.executable -m benchmarks.*` with `shell=False`, `cwd=repo_root`, one at a
  time, with logs under `benchmarks/results/.console-jobs/`. A single launch is
  strict (it fails while another job runs); batch runs go through the parameter
  matrix endpoint, which queues combinations and reports rejected ones instead of
  failing the whole request. Job metadata is persisted in
  `benchmarks/results/.console-jobs/jobs.sqlite`, so history and logs survive a
  console restart; jobs left running by a previous process are reported as
  `failed` with `error="interrupted by restart"`.
- Without `--allow-jobs` the console is read-only for evaluation: it can browse,
  compare and rank existing artifacts but cannot start a run.
- Large artifacts (1.4 MB and up) are summarized server-side; rows are paginated,
  so the browser never downloads a whole artifact. Artifacts of 256 KB and above
  also get a `*.console-index.sqlite` sidecar cache next to them (safe to delete;
  rebuilt on demand, and skipped when the directory is not writable).
- Run detail can send one artifact row into the labeling workbench, which creates a
  real replayable retrieval trace in the console's own memory database. It never
  writes `relevant_ids`: labels stay an explicit human decision.
- Starting the console without `DMSA_CONSOLE_TOKEN` generates and persists a token
  in `~/.dmsa/console-token` and logs a ready URL containing `?token=...`; pass
  `--no-auth` to keep the old token-less behavior.
- Frontend changes are guarded by `node tools/frontend_check.mjs` and
  `node tools/frontend_smoke.mjs` (also run by `tests/test_console_frontend.py`).

## 七开关配对回放（SearchPolicy 默认值证据，2026-12-08）

逐开关合成语料、单变量配对检索回放（`run_replay` + `offline-rsi-gate-v3`，每开关
2 例）：

```powershell
python -m benchmarks.coding.switch_replay --out benchmarks/results/switch-replay-1208.json
```

实测（`official_score: null`）：`relation_window` recall 0→1（token +63%）、
`observation_weight` 0.5→1（+116%）、`slot_packing` 0.75→1（−1.1%，预算合规）、
`applicability` 0.5→1（−13.5%）、`lineage_window` 透明度送达 0→1（gate v3 通过）；
`verification_weight` 与 `history_chain` 命中集不变（机制探针分别为 +0.0025 分与
`[history-chain]` 回执送达）。语料为自建最小对照，只证明机制可判别；七开关默认值
保持 `0`，文档标注「需手动开启」。

## 真实历史语料的开关配对回放（2026-12-08）

`switch_replay_real.py` 把独立确认集冻结计划（8 份计划文件、134 例 = 67 任务 ×
2 噪声条件、9 仓）的真实提交历史轮次作检索语料，查询为真实提交标题，金标 =
相关条件轮次实际产出的全部切片（干扰轮次切片排除在金标外），逐开关单变量配对
回放（默认 vs 开启）：

```powershell
python -m benchmarks.coding.switch_replay_real --plan <frozen-plan.json> ... --out benchmarks/results/switch-replay-real-1208.json
```

基线（134 例）：mean recall 0.5040、mean NDCG 0.5988（仅相关历史组 0.6032 /
含干扰组 0.4049）。实测（`official_score: null`）：只有 `relation_window=3` 有
方向性微增——recall 0.5087（+0.47pp）、NDCG 0.6006、含干扰组 0.4142（+0.93pp）、
交付 token +1.7%（±5% 预算合规），但 `offline-rsi-gate-v3` **未通过**：逐例归因
1 例召回回退、2 例 NDCG 回退、9 例无收益却变贵（虽存在严格改善样本，不满足
「逐例不回退 + 无收益样本不许变贵」）。其余 6 开关（`verification_weight` /
`observation_weight` / `slot_packing` / `history_chain` / `applicability` /
`lineage_window`）命中集零变化、召回与 NDCG 零净增（`history_chain` 仅 +2.2%
token 送达链回执）。结论：无开关满足「真实语料配对净增 + 门禁」，默认值保持
`0`、文档保持「需手动开启」；`relation_window` 的噪声组微增留待解题器侧证据。

`structure_replay_probe.py` 在同一语料上做 AST 结构边（calls/flows/imports）
同库消融：先测边在场、删边复测，交叉默认 / `relation_window=3` 两臂。
三阶段实测：① 初版 `structure_edges_deleted = 0`——`extract_structure` 只解析
整段纯 Python，对话式历史切片（正文 + 围栏 / 统一 diff 片段）不产出任何边，
AST 默认路径完全不触发，续二十 `relation_window` 微增全部来自正则锚点关系
（touches_file / defines_*）；② 补围栏块解析后该语料仍 0 边（历史代码形态是
diff 片段而非围栏）；③ 再补「diff 还原视图按顶层 def/class 切块」后 657 条
唯一消息中 32 条产出 87 条边（写入切片侧 212 条），消融 **边际影响仍为 0**——
212 条边存在与否不改变 134 例金标的 top-5 召回与 NDCG。即 AST 结构路径现已在
diff 片段历史上可判别、数据面完整，但不声称该语料上有检索提升。

## 独立确认集扩样批次（2026-12-08）

`independent_expand.py` 对 lab 真实仓按公开提交标题做确定性筛选（仅
test-AST 变更、父版失败 / 任务版通过双向标定、历史须同时具备词面重叠与
零重叠祖先组），每批写新冻结计划文件、既有文件不动。批次实测
（`official_score: null`，`quota` = 每仓每 kind 上限，配对 = 去重后任务数）：

| 批次 | 仓 | quota | 落盘配对 | 耗时 |
| --- | --- | --- | --- | --- |
| b1 | boltons + humanize | 2 | 8 | 1m32s |
| b2 | tenacity + toolz + sortedcontainers | 3 | 6（toolz/sortedcontainers 0） | 3m6s |
| b3 | blinker + jmespath + bidict + cachetools | 4 | 17（bidict 0） | 9m4s |
| b4 | boltons + humanize | 6 | 24 | 3m45s |
| b5 | boltons | 11 | 22 | 4m8s |
| b6 | humanize | 7 | 14 | 2m44s |

候选确定性前缀意味着 b5 ⊃ b4 ⊃ b1（boltons）、b6 ⊃ b4 ⊃ b1（humanize）；
**统计口径 = 按 `(repo, revision)` 去重后的并集**，含旧计划
`independent-plan.json`（4 配对）与 `cattrs-plan.json`（4 配对），合计
**67 配对 / 9 仓**：dev/bug 16、dev/feature 18、holdout/bug 17、
holdout/feature 16。筛选逐条记录在各文件 `screening` 字段（含历史测试
语法错误的 `infra: SyntaxError` 行）。P0-3「每子项 ≥16 配对、跨 ≥4 仓」
的语料侧至此达标；解题器侧测量仍待「首档回退上限 600→610」决定与模型档。

## P0-1 解题器配置实测：预算杠杆阶梯（2026-12-12 补）

复现命令（factorial 8 题、flush deep、每臂独立实验目录，回执可断点续跑）：

```
NO_PROXY='*' DMSA_BENCH_MODEL=qwen3:14b python -m benchmarks.coding.budget_ablation \
  <code-round4> <code-round4-confirm> <实验目录> --output <结果.json> --arms out768 --items factorial --flush deep
```

三档实测（产物均无 `official_score` 字段、本地代理指标）：
`budget-ablation-1208-8b.json`（8B，base/out768）→ `budget-ablation-1209-14b.json`（14B，out768 + 610 收紧档）→
`budget-ablation-1209-14b-out1024-rerun.json`（14B，out1024；`budget-ablation-1209-14b-out1024.json` 为白名单
未放开时的配置拒绝记录）。`baseline_pass` 均 0/8；`applied` 0.5→0.5→0.75、`malformed_json` 首轮率 0.5→0.5→0.25；
boltons 2 行在 1024 仍 `done_reason=length`（实测 `output_tokens=1024` 写满，其余行仅 48–994）。
610 收紧档（`generation_cache.REPLACEMENT_CAPS`）两批均零触发；主路径已知失败标记（`known-failures.json`）
在缓存目录内，换模型/端点后删除该文件恢复原样重试。

注意：`public_solver.solve` 的首轮输出分配白名单为 (256, 384, 512, 768, 1024)，≥512 档单次生成全额给首轮；
跑批机器需 Ollama 在线（127.0.0.1:11434）并设 `NO_PROXY='*'`（Clash 代理会拦截本机请求）。

## 编辑表示改造与 gold 可表达性 oracle（2026-12-12）

背景与决策点见立项讨论稿 `docs/design/edit-surface-redesign-1212.md`：32B out1024 的
`python_syntax` 失败（多行代码串在 JSON `replacement` 里被缩进/转义破坏）指向编辑表示问题，
阶梯收口后立项改造输出协议。

SEARCH/REPLACE 协议（`public_solver.solve(..., search_replace=True)`）：自由文本三标记块
（`<<<<<<< SEARCH` / `=======` / `>>>>>>> REPLACE`），SEARCH 块必须在已展示行内唯一匹配，
翻译为行区间编辑复用 `edit_application`；`generation_cache` 的 `schema=None` 即自由文本请求
（不带 `format` 键）。与语句菜单 / 函数契约互斥，`choose one edit format` 预检拦截。

gold 可表达性 oracle（确定性、不耗模型预算；`benchmarks/results/edit-surface-oracle-1212.json`）：

~~~text
NO_PROXY='*' python -m benchmarks.coding.edit_surface_trials oracle \
  <code-round4> <code-round4-confirm> <实验目录> --output benchmarks/results/edit-surface-oracle-1212.json
~~~

逐题抽取真修复（revision→task diff，测试文件改动由判分侧消费、单独计数排除），判定
gold 行区间/插入锚点是否落在「只编辑展示行」表面内。实测 8 行冻结子集：humanize ca892、
marshmallow 5761 两任务 4 行可表达；boltons 673e（行 61 未展示 + 插入锚点未展示）与
tenacity 815c（3 处插入锚点未展示、`tenacity/__init__.py` 整文件不在展示面）4 行
**结构性不可达**——该子集 `baseline_pass` 的结构性上限是 4/8 行，0/8 阶梯此前把表面覆盖不足
与模型失败混为一体。

配对实测（sr / statement 双臂 × 8 行，按 (project, task, noise) 配对 out1024 基线，
逐行落盘可断点续跑）：

~~~text
NO_PROXY='*' DMSA_BENCH_MODEL=qwen3:32b python -m benchmarks.coding.edit_surface_trials run \
  <code-round4> <code-round4-confirm> <实验目录> --output benchmarks/results/edit-surface-1212-32b.json \
  --arms sr,statement --pair benchmarks/results/budget-ablation-1212-32b-out1024.json
~~~

超时口径：`generation_cache.ATTEMPT_TIMEOUT = 1200`。实测 32B Q4_K_M（6.4GB 显存 offload）
prompt eval ~92ms/token、生成 ~0.36s/token，3k token prompt + 满 1024 输出最坏约 650s，
旧硬编码 360s 会在慢档超时并致首跑崩溃（`TimeoutError` 裸抛绕过重试）。网络失败按可重试计，
且不写 `known-failures.json`——该标记只记「请求全部到达服务端且全部缺 usage」的确定性失败。
产物口径同 1208-8b：无 `official_score` 字段、本地代理指标。

解析器容错阶梯（实测五类系统性伪影后加）：SEARCH 侧「原样 → 剥「N|」行号前缀 → 剥行尾
字面量 `\n` → 剥一层 JSON 习惯的 `\"`/`\'` 引号转义」（累积）+ 恒定缩进平移命中
（替换行同量回锚），每档由唯一落位校验把关；整块落不上时剪纯上下文救援（两侧完全相同
的未命中行可剪，只留精确命中的连续核心行；两侧不一致的未命中行照旧拒绝）。REPLACE 侧与
SEARCH 侧解耦独立择优，按落地后整文件 `compile` 在「原样 / 剥行尾 \n / 再剥引号转义」间
取值，转换越少越优先。产物按「旧回执不删」：`edit-surface-1212-32b.json`（v0）、
`-rerun.json`（仅剥前缀）、`-rerun2.json`（REPLACE 同变换）、`-rerun3.json`（未含行尾
`\n` 档）、`-rerun4.json`（未含剪上下文）、`-rerun5.json`（未含缩进平移）为过程口径，
权威产物 `edit-surface-1212-32b-rerun6.json`（全部档就位后统一复判）。

## 评测前自检统一入口（2026-12-13，goal 批）

一条命令对一次实验的输入与既有回执做停机类体检，输出
`benchmarks/results/eval-precheck-<MMDD>.json`：

```powershell
& .venv\Scripts\python.exe -m benchmarks.coding.eval_precheck `
  --plan <冻结计划.json> `
  --registry benchmarks/results/task-registry.json `
  --arms base,out512 `
  --result <实验结果.json> `
  --fingerprint <期望嵌入指纹> `
  --output benchmarks/results/eval-precheck-1213.json
```

九项检查（每项 `status ∈ {pass, fail, unknown, not_applicable}` + 是否停机类）：
预算契约（`budget_contract`）、留出题登记（`task_registry`，任务键 = 目标提交
`case.task`）、运行清单（`run_manifest`）、结果完整性（`result_integrity`）、
证据合表（`evidence_join`，需 `--qa/--evidence/--retrieval`）、截止点可见性
（`--visibility`，传 `audit_plan` 落盘报告）、对照预检（`--contrast`）、可触发
先验（`--eligibility`）、嵌入指纹（`--result` + `--fingerprint`）。任一停机类
`fail` → `ok_to_spend_budget=false`。全部输入缺失时 `true` 无体检意义
（`n_applicable=0`）。

2026-12-13 首跑实测：goal-independent 计划 8 行（4 题 × 2 噪声）全部
`viewed at 2026-12-08`（独立队列实验已消费），`ok_to_spend_budget=false` ——
与方案 §2.3 的人工核验结论一致，这批题不能进首次盲验。

## 12 题机制预试验（2026-12-13，goal 批）

选题一 / 选题三的可行性预试验。同一份检索命中按四组交给解题器：`nomem`（不给记忆）、
`raw`（命中按检索名次朴素拼接，只去逐字重复）、`rules`（条件交付规则版，与
`solver_delivery` 共用 `plan_delivery`）、`verify_<policy>`（规则版之上，按策略挑检查在
**截止点检出**上各跑一次真实 pytest，结论行放在证据正文最前；`never` 不做核验，就是
「从不查」的对照臂）。每题每臂一次 256 token 首轮求解，纠错重试另计。

**花预算之前**（全部确定性，不调模型）：

```powershell
# 1. 冻结选题：开发题里按仓均衡抽 12 道；已存在且内容不同则拒绝覆盖
python -m benchmarks.coding.pilot_plan --lab <实验目录> [--lab ...] `
  --registry benchmarks/results/task-registry.json `
  --out benchmarks/results/mechanism-pilot-plan-<MMDD>.json

# 2. 记忆侧材料：给历史回合补真实工具回执（父版本与目标提交各跑一次测试）
python -m benchmarks.coding.history_receipts --plan <冻结计划> --lab <实验目录> `
  --minutes 30 --cache <实验目录>/receipt-cache.json `
  --output <实验目录>/history-receipts-<MMDD>.json

# 3. 补齐登记表父版本（跨版本近重复判定要用；只改 parent_revision 一个字段）
python -m benchmarks.coding.registry_parents --registry benchmarks/results/task-registry.json `
  --lab <实验目录>

# 4. 自检：预试验口径（臂表 pilot，用途 development）
& .venv\Scripts\python.exe -m benchmarks.coding.eval_precheck `
  --arm-table pilot --purpose development `
  --plan <冻结计划> --registry benchmarks/results/task-registry.json `
  --arms nomem,raw,rules,verify_active `
  --visibility <实验目录>/visibility-<tag>.json `
  --contrast <实验目录>/contrast-<tag>.json `
  --eligibility <实验目录>/eligibility-<tag>.json `
  --output benchmarks/results/eval-precheck-pilot-<MMDD>.json
```

`--purpose` 两个口径方向相反、缺一不可：`development`（预试验 / 调参）要求计划题是登记
在册的**开发题**（已永久降级的视为开发题），**未查看的保留题一律拦下**——拿它调参就把它
烧掉了，这比「看过开发题」严重得多；`blind`（首次盲验 / 确认实验）要求计划题不得已
查看，开发题看过结果也不再是首次盲验。实测：预试验计划在 `development` 口径通过，换成
`blind` 口径被拦（2 道 markupsafe 已查看）；ext-1208-b4 计划在 `development` 口径被拦
（12 道留出候选）。

步骤 4 的三份报告取自 `mechanism_pilot` 准备阶段落盘的 `pilot-prepare-<tag>.json`
（`visibility` / `contrast` / `memory.switch_eligibility`）。**`<tag>` 换了就要重新出**：
准备文件按 tag 只增不改，重算摘要与已落盘的不一致时入口拒绝运行。

**跑臂**：

```powershell
$env:DMSA_BENCH_MODEL='qwen3:32b'
& .venv\Scripts\python.exe -m benchmarks.coding.mechanism_pilot `
  --exp <实验目录> --receipts <实验目录>/history-receipts-<MMDD>.json `
  --plan benchmarks/results/mechanism-pilot-plan-<MMDD>.json `
  --lab <实验目录> [--lab ...] --tag <tag> `
  --arms nomem,raw,rules,verify_active --max-first-round 48 `
  --output benchmarks/results/mechanism-pilot-<MMDD>.json
```

入口先核对两件事再花预算：回执清单里的题与冻结计划逐题一致（题目没有被换过）、重算的
各臂证据摘要与准备文件一致（自检通过的输入就是送进模型的输入）。结果文件已存在拒绝
覆盖；首轮生成累计到 `--max-first-round` 立即停（提示已在缓存里的行不算）。读数：
`by_arm`（相对无记忆的救回 / 带坏 / 净救回）、`stop_conditions`、`falsifications`、
`failure_modes`、`old_test_guard`。四条停机条件——提示都相同 / 补丁都无法应用 / 人工证据
无法被使用 / 无记忆基线一题都解不对——命中即如实报「不可估计」并停，不扩样、不换题。

**跑完之后**（顺序固定）：

```powershell
# 1. 跑后自检: 带 --manifest 与 --result, 九项检查全部落地; 结果文件必须有逐臂 groups,
#    且与行重算一致（result_integrity）, 否则 ok_to_spend_budget=false
& .venv\Scripts\python.exe -m benchmarks.coding.eval_precheck `
  --arm-table pilot --purpose development `
  --plan benchmarks/results/mechanism-pilot-plan-<MMDD>.json `
  --registry benchmarks/results/task-registry.json `
  --arms nomem,raw,rules,verify_active `
  --manifest <实验目录>/mechanism-pilot-<MMDD>.manifest.json `
  --result benchmarks/results/mechanism-pilot-<MMDD>.json `
  --visibility <实验目录>/visibility-<tag>.json `
  --contrast <实验目录>/contrast-<tag>.json `
  --eligibility <实验目录>/eligibility-<tag>.json `
  --output benchmarks/results/eval-precheck-pilot-<MMDD>-post.json

# 2. 12 道预试验题在登记表里标记已查看（预试验是开发实验, 看过就看过, 不许再进盲验）
& .venv\Scripts\python.exe -m benchmarks.coding.registry_mark `
  --plan benchmarks/results/mechanism-pilot-plan-<MMDD>.json `
  --registry benchmarks/results/task-registry.json
```

**判分异常**：判分器把 pytest 退出码 2（收集失败 / 环境异常）单独记 `unscorable`，
不当成「没解对」也不当成通过；读数里 `unscorable` 单列。同一个补丁多臂共用一份生成
缓存——两臂提示逐字相同时第二臂不再调模型（`cache_hit=true`），这不算独立执行，
运行清单里标 `cache_hit_repeat`。

## 位置补读供给侧实测（2026-12-14，goal 批）

选题二 / P0-E 的确定性诊断：同一批题、同一份规则版证据、同一版检出，量「256 token
补读额度怎么花，能让可编辑范围多够到多少参考修复」。不调模型，一分钟内出结果：

```powershell
& .venv\Scripts\python.exe -m benchmarks.coding.localization_pilot `
  --exp <实验目录> --receipts <实验目录>/history-receipts-<MMDD>.json `
  --lab <实验目录> [--lab ...] --tag <tag> `
  --output benchmarks/results/localization-pilot-<MMDD>.json
```

六个臂：基线面（只编辑已展示行）、四种补读花法、`gold_position` 上限诊断（位置由程序
从参考修复推出，**不是人工标注**）。读「参考修复完整可表达的题数 / 够得着的 hunk 数 /
命中修复行的题数」；「可表达」只说明编辑表面够得着，不说明模型能解对。记忆库必须是
准备阶段落盘的那一份（`--tag` 对得上），否则拒绝运行。

## 真实测试轨迹：跨实验目录（2026-12-14，goal 批）

「3 仓 × 3 题」评测侧数据集的构建入口（记忆侧材料走 `history_receipts`，见上）：

```powershell
& .venv\Scripts\python.exe -m benchmarks.coding.real_trajectories_labs `
  --plan <冻结计划.json> --lab <实验目录> [--lab ...] `
  --per-repo 3 --minutes 60 `
  --output <实验目录>/real-trajectories-labs-<MMDD>.json
```

按仓配额选题（计划顺序里每个仓的前 N 道，**不按结果挑题**），把选题按实验目录分组后
逐组复用 `real_trajectories.run_plan`：任务时代的测试文件 × 旧源码 / 修复后源码的逐检查
复测对。本入口不发布经验卡（参考修复是截止点之后的提交）；时间预算用尽后没轮到的题
如实记 `time_budget`，检出缺失记 `repo checkout missing on disk`，不悄悄少题。
