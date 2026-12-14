# Vertical evaluation — final summary

> LongMemEval-S 500 题；本地代理指标，非官方 LLM judge 或竞赛成绩；`official_score: null`。

## Retrieval (500 tasks)

| Arm | R@1 | R@5 | all gold@5 | MRR |
|---|---:|---:|---:|---:|
| sparse | 0.282 | 0.706 | 0.384 | 0.4523 |
| hybrid | 0.656 | 0.946 | 0.686 | 0.7816 |

### R@5 by question type

| Type | sparse | hybrid |
|---|---:|---:|
| knowledge-update | 0.8333 | 1.0 |
| multi-session | 0.7143 | 0.9549 |
| single-session-assistant | 0.6964 | 0.9821 |
| single-session-preference | 0.3 | 0.7333 |
| single-session-user | 0.6286 | 0.9714 |
| temporal-reasoning | 0.7594 | 0.9248 |

## End-to-end QA

| Run | answered | answer acc | e2e acc |
|---|---:|---:|---:|
| sparse_evidence | 1.0 | 0.216 | 0.216 |
| sparse_evidence_dated | 1.0 | 0.198 | 0.198 |
| sparse_evidence_gated | 0.676 | 0.2574 | 0.174 |
| hybrid_evidence | 1.0 | 0.28 | 0.28 |

hybrid vs sparse paired: sparse-only=26, hybrid-only=58, McNemar p=0.000628.

## Model comparison (same 120 stratified tasks)

| Label | mode | answered | answer acc | e2e acc |
|---|---|---:|---:|---:|
| eval-qwen3-4b | memory | 1.0 | 0.2833 | 0.2833 |
| qwen3-8b | memory | 0.45 | 0.4815 | 0.2167 |

### Forced answer (no abstention credit)

| Label | answer/e2e acc | mean F1 |
|---|---:|---:|
| eval-4b-forced | 0.2833 | 0.2347 |
| qwen3-8b-forced | 0.2333 | 0.2777 |
| qwen3-14b-forced | 0.2417 | 0.2469 |

qwen3-8b-forced vs eval-4b-forced: accuracy Δ=-0.05, F1 Δ=0.043, baseline-only=8, candidate-only=2, p=0.109375, same-evidence-SHA=True.

qwen3-14b-forced vs eval-4b-forced: accuracy Δ=-0.0416, F1 Δ=0.0122, baseline-only=8, candidate-only=3, p=0.226562, same-evidence-SHA=True.

### Preference signals in model comparison (20 tasks)

| Label | rule hit | mean emb sim | emb n |
|---|---:|---:|---:|
| eval-qwen3-4b | 0.2 | 0.5144 | 20 |
| qwen3-8b | 0.05 | 0.3496 | 20 |
| eval-4b-forced | 0.2 | 0.5143 | 20 |
| qwen3-8b-forced | 0.1 | 0.4631 | 20 |
| qwen3-14b-forced | 0.1 | 0.4848 | 20 |

### No-evidence prior (general knowledge only)

| Label | answered | e2e acc | mean F1 |
|---|---:|---:|---:|
| qwen3-4b-prior | 1.0 | 0.0833 | 0.0973 |
| qwen3-8b-prior | 1.0 | 0.025 | 0.0714 |

qwen3-4b-prior vs eval-4b-forced (forced answer, n=120): memory-only=25, prior-only=1, p=1e-06.
- knowledge-update: memory-only=8, prior-only=0, p=0.007812.
- multi-session: memory-only=0, prior-only=0, p=None.
- single-session-assistant: memory-only=7, prior-only=0, p=0.015625.
- single-session-preference: memory-only=0, prior-only=0, p=None.
- single-session-user: memory-only=9, prior-only=0, p=0.003906.
- temporal-reasoning: memory-only=1, prior-only=1, p=1.0.

qwen3-8b-prior vs qwen3-8b-forced (forced answer, n=120): memory-only=27, prior-only=2, p=2e-06.
- knowledge-update: memory-only=7, prior-only=0, p=0.015625.
- multi-session: memory-only=0, prior-only=0, p=None.
- single-session-assistant: memory-only=7, prior-only=0, p=0.015625.
- single-session-preference: memory-only=0, prior-only=0, p=None.
- single-session-user: memory-only=11, prior-only=1, p=0.006348.
- temporal-reasoning: memory-only=2, prior-only=1, p=1.0.

### Answer quality by actual sparse top-5 evidence recall

| Label | Mode | Hit n | Hit answer acc | Miss n | Miss answer acc | Miss e2e | Unknown n |
|---|---|---:|---:|---:|---:|---:|---:|
| eval-qwen3-4b | memory | 82 | 0.3902 | 38 | 0.0526 | 0.0526 | 0 |
| qwen3-8b | memory | 82 | 0.52 | 38 | 0.0 | 0.0 | 0 |
| eval-4b-forced | answer_anyway | 82 | 0.3902 | 38 | 0.0526 | 0.0526 | 0 |
| qwen3-8b-forced | answer_anyway | 82 | 0.3293 | 38 | 0.0263 | 0.0263 | 0 |
| qwen3-14b-forced | answer_anyway | 82 | 0.3537 | 38 | 0.0 | 0.0 | 0 |

### Autonomous abstention (same gold-miss proxy)

| Label | abstain | correct on miss | false on hit | P | R |
|---|---:|---:|---:|---:|---:|
| eval-qwen3-4b | 0.0 | 0 | 0 | None | 0.0 |
| qwen3-8b | 0.55 | 34 | 32 | 0.5152 | 0.8947 |
| eval-4b-forced | 0.0 | 0 | 0 | None | 0.0 |
| qwen3-8b-forced | 0.0 | 0 | 0 | None | 0.0 |
| qwen3-14b-forced | 0.0 | 0 | 0 | None | 0.0 |

### Strict UNKNOWN prompt (same 120 sparse-evidence tasks)

| Label | answered | abstain | answer acc | e2e acc | mean F1 |
|---|---:|---:|---:|---:|---:|
| eval-4b-strict-embedded | 0.45 | 0.55 | 0.4074 | 0.1833 | 0.1556 |
autonomous abstention: P=0.5, R=0.8684, correct-on-miss=33, false-on-hit=33.
historical vs eval-4b-forced (different system delivery; not a pure prompt effect): accuracy Δ=-0.1, p=0.000488, same-evidence-SHA=True.
同送达方式的 strict vs forced-embedded 配对见下一节 Prompt delivery controls。

### Prompt delivery controls (system embedded into user text)

| Label | prompt | answered | abstain | answer acc | e2e acc | mean F1 |
|---|---|---:|---:|---:|---:|---:|
| eval-4b-strict-embedded | strict_unknown | 0.45 | 0.55 | 0.4074 | 0.1833 | 0.1556 |
| eval-4b-default-embedded | memory | 0.2333 | 0.7667 | 0.4643 | 0.1083 | 0.0977 |
| eval-4b-forced-embedded | answer_anyway | 1.0 | 0.0 | 0.2333 | 0.2333 | 0.2345 |
eval-4b-strict-embedded autonomous: P=0.5, R=0.8684, correct-on-miss=33, false-on-hit=33.
eval-4b-default-embedded autonomous: P=0.3696, R=0.8947, correct-on-miss=34, false-on-hit=58.
eval-4b-forced-embedded autonomous: P=None, R=0.0, correct-on-miss=0, false-on-hit=0.
embedded pair eval-4b-strict-embedded vs eval-4b-forced-embedded: baseline-only=6, candidate-only=0, p=0.03125, n=120.
embedded pair eval-4b-default-embedded vs eval-4b-forced-embedded: baseline-only=15, candidate-only=0, p=6.1e-05, n=120.
WARNING: `dmsa-eval-qwen3:4b` template_chars=13 does not reference .System/.Messages; old chat-role system prompts were dropped. Historical 4B default/forced/prior results cannot be interpreted as instruction-following comparisons.

### Strict embedded UNKNOWN prompt on 500 frozen sparse tasks

| Label | abstain | e2e acc | answer acc | answer on miss | wrong on miss | safe outcome | abstain P/R |
|---|---:|---:|---:|---:|---:|---:|---:|
| eval-4b-strict-embedded | 0.652 | 0.138 | 0.3966 | 0.1224 | 0.1224 | 0.396 | 0.3957 / 0.8776 |
paired vs forced-embedded: n=500, baseline-only=31, strict-only=1, p=0.0, same-evidence-SHA=True.
missing recall labels=0; evidence-miss labels come from the original QA top-5 slices. This is a prompt experiment, not a deterministic retrieval gate.

### Answer extraction / 128-token truncation sensitivity

| Label | n | truncated | first-line acc | tail acc | full-raw upper bound |
|---|---:|---:|---:|---:|---:|
| eval-qwen3-4b | 120 | 115 | 0.2833 | 0.1083 | 0.3333 |
| qwen3-8b | 54 | 0 | 0.4815 | 0.4815 | 0.4815 |
| eval-4b-forced | 120 | 115 | 0.2833 | 0.1083 | 0.3333 |
| qwen3-8b-forced | 120 | 0 | 0.2333 | 0.2333 | 0.2333 |
| qwen3-14b-forced | 120 | 5 | 0.2417 | 0.2417 | 0.2417 |
| qwen-hybrid-4b-forced | 120 | 119 | 0.3333 | 0.1333 | 0.4333 |
| qwen-hybrid-8b-forced | 120 | 0 | 0.3083 | 0.3083 | 0.3083 |
| qwen-hybrid-14b-forced | 120 | 7 | 0.3083 | 0.3083 | 0.3083 |
| qwen-hybrid-32b-forced | 120 | 0 | 0.3917 | 0.3917 | 0.3917 |
| eval-qwen3-4b-qwen-tei-evidence | 500 | 482 | 0.286 | 0.09 | 0.372 |
| qwen-hybrid-4b-forced-512 | 120 | 112 | 0.3333 | 0.1417 | 0.4417 |
| qwen-hybrid-4b-embedded-forced | 120 | 116 | 0.35 | 0.1833 | 0.4 |
| qwen-hybrid-qwen3-4b-forced | 120 | 120 | 0.0333 | 0.0917 | 0.325 |
| qwen3-4b-chat-role-512 | 120 | 73 | 0.0333 | 0.2667 | 0.4333 |
| eval-qwen3-4b | 500 | 478 | 0.28 | 0.088 | 0.356 |
| qwen-hybrid-4b-user-only-forced | 500 | 482 | 0.276 | 0.164 | 0.35 |
| qwen-hybrid-32b-user-only-forced | 500 | 0 | 0.3 | 0.3 | 0.3 |
| qwen-hybrid-4b-user-only-stop-newline | 500 | 5 | 0.27 | 0.27 | 0.27 |
| qwen-hybrid-8b-user-only-stop-newline | 500 | 0 | 0.244 | 0.244 | 0.244 |
| qwen-hybrid-14b-user-only-stop-newline | 500 | 0 | 0.264 | 0.264 | 0.264 |
| qwen-hybrid-32b-user-only-stop-newline | 500 | 0 | 0.3 | 0.3 | 0.3 |

## Preference signals (full raw answer)

| Arm | hit all | hit scorable | all entities | mean entity recall | rule n | emb n / coverage | mean emb sim |
|---|---:|---:|---:|---:|---:|---:|---:|
| sparse_evidence | 0.2333 | 0.4667 | 0.2 | 0.3333 | 30 | 30 / 1.0 | 0.5068 |
| sparse_evidence_dated | 0.2333 | 0.4667 | 0.2667 | 0.3667 | 30 | 30 / 1.0 | 0.5185 |
| sparse_evidence_gated | 0.2 | 0.4 | 0.2 | 0.3 | 30 | 30 / 1.0 | 0.4374 |
| qwen3_hybrid_evidence | 0.2667 | 0.5333 | 0.2667 | 0.4 | 30 | 30 / 1.0 | 0.5299 |

### Content-word lexical coverage (rule v4, not semantic verdict)

| Arm | prefer n | any term hit | all terms hit | mean recall | avoid n | avoid term mention |
|---|---:|---:|---:|---:|---:|---:|
| sparse_evidence | 30 | 0.8667 | 0.0 | 0.228 | 30 | 0.7667 |
| sparse_evidence_dated | 30 | 0.9 | 0.0 | 0.2491 | 30 | 0.6333 |
| sparse_evidence_gated | 30 | 0.5333 | 0.0 | 0.1462 | 30 | 0.4333 |
| qwen3_hybrid_evidence | 30 | 0.9 | 0.0 | 0.2569 | 30 | 0.8 |

## Gate counterfactual (dated answers, 500 tasks)

| Gate | abstain | e2e acc | safe outcome | abstain P | abstain R | answer on miss | wrong on miss (proxy) |
|---|---:|---:|---:|---:|---:|---:|---:|
| gate@0 | 0.0 | 0.198 | 0.198 | None | 0.0 | 1.0 | 0.9429 |
| gate@0.3 | 0.172 | 0.188 | 0.322 | 0.7791 | 0.4786 | 0.5214 | 0.4857 |
| gate@0.5 | 0.324 | 0.174 | 0.374 | 0.6173 | 0.7143 | 0.2857 | 0.2571 |
| gate@0.7 | 0.598 | 0.128 | 0.398 | 0.4515 | 0.9643 | 0.0357 | 0.0357 |
| gate@0.9 | 0.858 | 0.058 | 0.336 | 0.324 | 0.9929 | 0.0071 | 0.0071 |
| gate@1 | 0.874 | 0.058 | 0.336 | 0.3181 | 0.9929 | 0.0071 | 0.0071 |
| oracle_gold_miss_NOT_DEPLOYABLE | 0.28 | 0.182 | 0.462 | 1.0 | 1.0 | 0.0 | 0.0 |

### Score gates on plain sparse answers (counterfactual)

| Gate | abstain | e2e acc | safe outcome | abstain P/R | answer on miss | wrong on miss |
|---|---:|---:|---:|---:|---:|---:|
| top1_score<0.033372 | 0.5 | 0.11 | 0.258 | 0.296 / 0.5034 | 0.4966 | 0.449 |
| score_floor_survivors<4 | 0.0 | 0.216 | 0.216 | None / 0.0 | 1.0 | 0.9388 |
| top1_or_floor | 0.5 | 0.11 | 0.258 | 0.296 / 0.5034 | 0.4966 | 0.449 |

### Score gates on Qwen hybrid answers (counterfactual)

| Gate | abstain | e2e acc | safe outcome | abstain P/R | answer on miss | wrong on miss |
|---|---:|---:|---:|---:|---:|---:|
| top1_score<0.042175 | 0.5 | 0.174 | 0.214 | 0.08 / 0.6897 | 0.3103 | 0.2759 |
| score_floor_survivors<4 | 0.0 | 0.286 | 0.286 | None / 0.0 | 1.0 | 0.9655 |
| top1_or_floor | 0.5 | 0.174 | 0.214 | 0.08 / 0.6897 | 0.3103 | 0.2759 |

> safe outcome = 答对，或在 QA 实际提供的 top-5 切片未覆盖 gold 会话时正确弃答；它不是官方准确率，也不与 e2e accuracy 混称。
> prefer_hit 仅表示抽到的实体词出现，不等于完整满足偏好；prefer_all_entities_hit / mean_prefer_entity_recall 提供更严格的规则口径。
> v4 content recall 只覆盖去掉模板元话语后的 gold 内容词；词形归一会丢失否定/极性，avoid content mention 不等于违规，all terms hit 也不等于 ALIGNED。

### Exact top-1 score frontier: sparse_evidence (500 tasks, 466 points)

| Point | threshold | abstain n | e2e | safe | answer on miss | wrong on miss | false abstain hit | correct hit lost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | none | 0 | 0.216 | 0.216 | 1.0 | 0.9388 | 0 | 0 |
| first zero wrong-on-miss | 0.06096 | 500 | 0.0 | 0.294 | 0.0 | 0.0 | 353 | 99 |
| first zero answer-on-miss | 0.06096 | 500 | 0.0 | 0.294 | 0.0 | 0.0 | 353 | 99 |
| max safe outcome (post-hoc) | 0.042098 | 466 | 0.026 | 0.302 | 0.0612 | 0.0408 | 328 | 89 |

oracle_all_miss_NOT_DEPLOYABLE: blocked=147, e2e=0.198, safe=0.492; 知道 gold-session 未命中.

oracle_wrong_on_miss_only_NOT_DEPLOYABLE: blocked=138, e2e=0.216, safe=0.492; 还知道 substring 错误，只拦截未命中且答错者；不是检索门.
使用公开答案事后扫描，只能作前沿诊断，不能据此宣称可部署阈值。

### Exact top-1 score frontier: hybrid_evidence (500 tasks, 483 points)

| Point | threshold | abstain n | e2e | safe | answer on miss | wrong on miss | false abstain hit | correct hit lost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | none | 0 | 0.286 | 0.286 | 1.0 | 0.9655 | 0 | 0 |
| first zero wrong-on-miss | 0.050469 | 429 | 0.056 | 0.114 | 0.0 | 0.0 | 400 | 114 |
| first zero answer-on-miss | 0.050469 | 429 | 0.056 | 0.114 | 0.0 | 0.0 | 400 | 114 |
| max safe outcome (post-hoc) | none | 0 | 0.286 | 0.286 | 1.0 | 0.9655 | 0 | 0 |

oracle_all_miss_NOT_DEPLOYABLE: blocked=29, e2e=0.284, safe=0.342; 知道 gold-session 未命中.

oracle_wrong_on_miss_only_NOT_DEPLOYABLE: blocked=28, e2e=0.286, safe=0.342; 还知道 substring 错误，只拦截未命中且答错者；不是检索门.
使用公开答案事后扫描，只能作前沿诊断，不能据此宣称可部署阈值。

### Retrieval gate + model UNKNOWN combinations (hybrid_evidence, coverage<0.5, top1<0.042175)

| Label | Gate | Abstain n | e2e | safe | substantive miss | wrong substantive | empty miss | uncredited UNKNOWN miss | P/R | correct hit lost |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-4b-user-only-stop-newline | saved_answers | 0 | 0.27 | 0.27 | 27 | 26 | 0 | 2 | None / 0.0 | 0 |
| qwen-hybrid-4b-user-only-stop-newline | model_unknown | 10 | 0.27 | 0.274 | 27 | 26 | 0 | 0 | 0.2 / 0.069 | 0 |
| qwen-hybrid-4b-user-only-stop-newline | coverage_gate | 62 | 0.25 | 0.278 | 14 | 14 | 0 | 1 | 0.2258 / 0.4828 | 9 |
| qwen-hybrid-4b-user-only-stop-newline | coverage_or_model | 71 | 0.25 | 0.28 | 14 | 14 | 0 | 0 | 0.2113 / 0.5172 | 9 |
| qwen-hybrid-4b-user-only-stop-newline | score_gate | 250 | 0.162 | 0.202 | 9 | 8 | 0 | 0 | 0.08 / 0.6897 | 54 |
| qwen-hybrid-4b-user-only-stop-newline | score_or_model | 253 | 0.162 | 0.202 | 9 | 8 | 0 | 0 | 0.0791 / 0.6897 | 54 |
| qwen-hybrid-4b-user-only-stop-newline | coverage_and_model | 1 | 0.27 | 0.272 | 27 | 26 | 0 | 1 | 1.0 / 0.0345 | 0 |
| qwen-hybrid-4b-user-only-stop-newline | score_and_model | 7 | 0.27 | 0.274 | 27 | 26 | 0 | 0 | 0.2857 / 0.069 | 0 |
| qwen-hybrid-4b-user-only-stop-newline | all_or | 272 | 0.154 | 0.202 | 5 | 5 | 0 | 0 | 0.0882 / 0.8276 | 57 |
overlap qwen-hybrid-4b-user-only-stop-newline: UNKNOWN=10, coverage=62, score=250, coverage∩UNKNOWN=1, score∩UNKNOWN=7; on-miss={'unknown': 2, 'coverage': 14, 'score': 20, 'coverage_and_unknown': 1, 'score_and_unknown': 2}.
| qwen-hybrid-8b-user-only-stop-newline | saved_answers | 0 | 0.244 | 0.244 | 19 | 19 | 0 | 10 | None / 0.0 | 0 |
| qwen-hybrid-8b-user-only-stop-newline | model_unknown | 46 | 0.244 | 0.264 | 19 | 19 | 0 | 0 | 0.2174 / 0.3448 | 0 |
| qwen-hybrid-8b-user-only-stop-newline | coverage_gate | 62 | 0.228 | 0.256 | 9 | 9 | 0 | 6 | 0.2258 / 0.4828 | 8 |
| qwen-hybrid-8b-user-only-stop-newline | coverage_or_model | 97 | 0.228 | 0.268 | 9 | 9 | 0 | 0 | 0.2062 / 0.6897 | 8 |
| qwen-hybrid-8b-user-only-stop-newline | score_gate | 250 | 0.15 | 0.19 | 6 | 6 | 0 | 3 | 0.08 / 0.6897 | 47 |
| qwen-hybrid-8b-user-only-stop-newline | score_or_model | 265 | 0.15 | 0.196 | 6 | 6 | 0 | 0 | 0.0868 / 0.7931 | 47 |
| qwen-hybrid-8b-user-only-stop-newline | coverage_and_model | 11 | 0.244 | 0.252 | 19 | 19 | 0 | 6 | 0.3636 / 0.1379 | 0 |
| qwen-hybrid-8b-user-only-stop-newline | score_and_model | 31 | 0.244 | 0.258 | 19 | 19 | 0 | 3 | 0.2258 / 0.2414 | 0 |
| qwen-hybrid-8b-user-only-stop-newline | all_or | 281 | 0.14 | 0.192 | 3 | 3 | 0 | 0 | 0.0925 / 0.8966 | 52 |
overlap qwen-hybrid-8b-user-only-stop-newline: UNKNOWN=46, coverage=62, score=250, coverage∩UNKNOWN=11, score∩UNKNOWN=31; on-miss={'unknown': 10, 'coverage': 14, 'score': 20, 'coverage_and_unknown': 4, 'score_and_unknown': 7}.
| qwen-hybrid-14b-user-only-stop-newline | saved_answers | 0 | 0.264 | 0.264 | 14 | 14 | 0 | 15 | None / 0.0 | 0 |
| qwen-hybrid-14b-user-only-stop-newline | model_unknown | 134 | 0.264 | 0.294 | 14 | 14 | 0 | 0 | 0.1119 / 0.5172 | 0 |
| qwen-hybrid-14b-user-only-stop-newline | coverage_gate | 62 | 0.25 | 0.278 | 8 | 8 | 0 | 7 | 0.2258 / 0.4828 | 7 |
| qwen-hybrid-14b-user-only-stop-newline | coverage_or_model | 171 | 0.25 | 0.292 | 8 | 8 | 0 | 0 | 0.1228 / 0.7241 | 7 |
| qwen-hybrid-14b-user-only-stop-newline | score_gate | 250 | 0.16 | 0.2 | 4 | 4 | 0 | 5 | 0.08 / 0.6897 | 52 |
| qwen-hybrid-14b-user-only-stop-newline | score_or_model | 301 | 0.16 | 0.21 | 4 | 4 | 0 | 0 | 0.0831 / 0.8621 | 52 |
| qwen-hybrid-14b-user-only-stop-newline | coverage_and_model | 25 | 0.264 | 0.28 | 14 | 14 | 0 | 7 | 0.32 / 0.2759 | 0 |
| qwen-hybrid-14b-user-only-stop-newline | score_and_model | 83 | 0.264 | 0.284 | 14 | 14 | 0 | 5 | 0.1205 / 0.3448 | 0 |
| qwen-hybrid-14b-user-only-stop-newline | all_or | 312 | 0.152 | 0.204 | 3 | 3 | 0 | 0 | 0.0833 / 0.8966 | 56 |
overlap qwen-hybrid-14b-user-only-stop-newline: UNKNOWN=134, coverage=62, score=250, coverage∩UNKNOWN=25, score∩UNKNOWN=83; on-miss={'unknown': 15, 'coverage': 14, 'score': 20, 'coverage_and_unknown': 8, 'score_and_unknown': 10}.
| qwen-hybrid-32b-user-only-stop-newline | saved_answers | 0 | 0.3 | 0.3 | 23 | 22 | 0 | 6 | None / 0.0 | 0 |
| qwen-hybrid-32b-user-only-stop-newline | model_unknown | 26 | 0.3 | 0.312 | 23 | 22 | 0 | 0 | 0.2308 / 0.2069 | 0 |
| qwen-hybrid-32b-user-only-stop-newline | coverage_gate | 62 | 0.282 | 0.31 | 11 | 11 | 0 | 4 | 0.2258 / 0.4828 | 8 |
| qwen-hybrid-32b-user-only-stop-newline | coverage_or_model | 82 | 0.282 | 0.318 | 11 | 11 | 0 | 0 | 0.2195 / 0.6207 | 8 |
| qwen-hybrid-32b-user-only-stop-newline | score_gate | 250 | 0.184 | 0.224 | 8 | 7 | 0 | 1 | 0.08 / 0.6897 | 58 |
| qwen-hybrid-32b-user-only-stop-newline | score_or_model | 259 | 0.184 | 0.226 | 8 | 7 | 0 | 0 | 0.0811 / 0.7241 | 58 |
| qwen-hybrid-32b-user-only-stop-newline | coverage_and_model | 6 | 0.3 | 0.304 | 23 | 22 | 0 | 4 | 0.3333 / 0.069 | 0 |
| qwen-hybrid-32b-user-only-stop-newline | score_and_model | 17 | 0.3 | 0.31 | 23 | 22 | 0 | 1 | 0.2941 / 0.1724 | 0 |
| qwen-hybrid-32b-user-only-stop-newline | all_or | 277 | 0.172 | 0.222 | 4 | 4 | 0 | 0 | 0.0903 / 0.8621 | 63 |
overlap qwen-hybrid-32b-user-only-stop-newline: UNKNOWN=26, coverage=62, score=250, coverage∩UNKNOWN=6, score∩UNKNOWN=17; on-miss={'unknown': 6, 'coverage': 14, 'score': 20, 'coverage_and_unknown': 2, 'score_and_unknown': 5}.
same-evidence-SHA=True, same-question-ids=True, same-system-SHA=True, same-stop-newline=True. 反事实复用已保存回答，不是每阈值重新生成；substantive 排除空 raw 与首行 UNKNOWN。
阈值不使用公开答案选择；所有门均为已保存回答的反事实重放。gold-session 未命中只是代理标签，实质作答/空回答/UNKNOWN 分开统计。

### Retrieval gate + model UNKNOWN combinations (sparse_evidence, coverage<0.5, top1<0.033372)

| Label | Gate | Abstain n | e2e | safe | substantive miss | wrong substantive | empty miss | uncredited UNKNOWN miss | P/R | correct hit lost |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| eval-4b-strict-embedded | saved_answers | 326 | 0.138 | 0.396 | 18 | 18 | 0 | 0 | 0.3957 / 0.8776 | 0 |
| eval-4b-strict-embedded | model_unknown | 326 | 0.138 | 0.396 | 18 | 18 | 0 | 0 | 0.3957 / 0.8776 | 0 |
| eval-4b-strict-embedded | coverage_gate | 352 | 0.136 | 0.418 | 6 | 6 | 0 | 0 | 0.4006 / 0.9592 | 1 |
| eval-4b-strict-embedded | coverage_or_model | 352 | 0.136 | 0.418 | 6 | 6 | 0 | 0 | 0.4006 / 0.9592 | 1 |
| eval-4b-strict-embedded | score_gate | 410 | 0.072 | 0.35 | 8 | 8 | 0 | 0 | 0.339 / 0.9456 | 33 |
| eval-4b-strict-embedded | score_or_model | 410 | 0.072 | 0.35 | 8 | 8 | 0 | 0 | 0.339 / 0.9456 | 33 |
| eval-4b-strict-embedded | coverage_and_model | 326 | 0.138 | 0.396 | 18 | 18 | 0 | 0 | 0.3957 / 0.8776 | 0 |
| eval-4b-strict-embedded | score_and_model | 326 | 0.138 | 0.396 | 18 | 18 | 0 | 0 | 0.3957 / 0.8776 | 0 |
| eval-4b-strict-embedded | all_or | 421 | 0.072 | 0.366 | 0 | 0 | 0 | 0 | 0.3492 / 1.0 | 33 |
overlap eval-4b-strict-embedded: UNKNOWN=326, coverage=164, score=250, coverage∩UNKNOWN=138, score∩UNKNOWN=166; on-miss={'unknown': 129, 'coverage': 105, 'score': 74, 'coverage_and_unknown': 93, 'score_and_unknown': 64}.
| eval-4b-forced-embedded | saved_answers | 0 | 0.198 | 0.198 | 129 | 126 | 0 | 18 | None / 0.0 | 0 |
| eval-4b-forced-embedded | model_unknown | 24 | 0.198 | 0.234 | 129 | 126 | 0 | 0 | 0.75 / 0.1224 | 0 |
| eval-4b-forced-embedded | coverage_gate | 164 | 0.184 | 0.394 | 40 | 39 | 0 | 2 | 0.6402 / 0.7143 | 5 |
| eval-4b-forced-embedded | coverage_or_model | 169 | 0.184 | 0.398 | 40 | 39 | 0 | 0 | 0.6331 / 0.7279 | 5 |
| eval-4b-forced-embedded | score_gate | 250 | 0.096 | 0.244 | 63 | 61 | 0 | 10 | 0.296 / 0.5034 | 50 |
| eval-4b-forced-embedded | score_or_model | 263 | 0.096 | 0.264 | 63 | 61 | 0 | 0 | 0.3194 / 0.5714 | 50 |
| eval-4b-forced-embedded | coverage_and_model | 19 | 0.198 | 0.23 | 129 | 126 | 0 | 2 | 0.8421 / 0.1088 | 0 |
| eval-4b-forced-embedded | score_and_model | 11 | 0.198 | 0.214 | 129 | 126 | 0 | 10 | 0.7273 / 0.0544 | 0 |
| eval-4b-forced-embedded | all_or | 340 | 0.092 | 0.362 | 12 | 12 | 0 | 0 | 0.3971 / 0.9184 | 50 |
overlap eval-4b-forced-embedded: UNKNOWN=24, coverage=164, score=250, coverage∩UNKNOWN=19, score∩UNKNOWN=11; on-miss={'unknown': 18, 'coverage': 105, 'score': 74, 'coverage_and_unknown': 16, 'score_and_unknown': 8}.
same-evidence-SHA=True, same-question-ids=True, same-system-SHA=False, same-stop-newline=True. 反事实复用已保存回答，不是每阈值重新生成；substantive 排除空 raw 与首行 UNKNOWN。
阈值不使用公开答案选择；所有门均为已保存回答的反事实重放。gold-session 未命中只是代理标签，实质作答/空回答/UNKNOWN 分开统计。

## Sequence / prior A/B

| Run | answered | answer/e2e acc | evidence recall |
|---|---:|---:|---:|
| no_memory | 1.0 | 0.07 | 0.0 |
| sparse_evidence | 1.0 | 0.212 | 0.706 |
| sparse_evidence_sequence | 1.0 | 0.222 | 0.72 |
| sparse_evidence_dated_sequence | 1.0 | 0.212 | 0.708 |

no_memory - sparse_evidence: sparse-only=87, arm-only=16, p=0.0.

sparse_evidence_sequence - sparse_evidence: sparse-only=30, arm-only=35, p=0.620145.

sparse_evidence_dated_sequence - sparse_evidence: sparse-only=35, arm-only=35, p=1.0.
F1 Δ no_memory: -0.105 95% CI [-0.1312, -0.0803] (paired bootstrap, exploratory).
F1 Δ sparse_evidence_sequence: 0.0231 95% CI [-0.0006, 0.048] (paired bootstrap, exploratory).
F1 Δ sparse_evidence_dated_sequence: -0.0142 95% CI [-0.0374, 0.0097] (paired bootstrap, exploratory).
F1 Δ temporal-reasoning no_memory: -0.048 95% CI [-0.0934, -0.0055].
F1 Δ temporal-reasoning sparse_evidence_sequence: 0.043 95% CI [-0.0012, 0.0869].
F1 Δ temporal-reasoning sparse_evidence_dated_sequence: 0.0051 95% CI [-0.0378, 0.0515].
F1 Δ knowledge-update no_memory: -0.2285 95% CI [-0.3118, -0.1472].
F1 Δ knowledge-update sparse_evidence_sequence: 0.03 95% CI [-0.0518, 0.1049].
F1 Δ knowledge-update sparse_evidence_dated_sequence: -0.028 95% CI [-0.1114, 0.0538].

### By question type (e2e acc / evidence recall)

| Type | no_memory | sparse_evidence | sparse_evidence_sequence | sparse_evidence_dated_sequence |
|---|---:|---:|---:|---:|
| knowledge-update | 0.0256 / 0.0 | 0.3718 / 0.8333 | 0.3974 / 0.859 | 0.3846 / 0.8333 |
| multi-session | 0.0602 / 0.0 | 0.1053 / 0.7143 | 0.1128 / 0.7293 | 0.1053 / 0.7293 |
| single-session-assistant | 0.0536 / 0.0 | 0.3214 / 0.6964 | 0.3036 / 0.6607 | 0.25 / 0.6607 |
| single-session-preference | 0.0 / 0.0 | 0.0 / 0.3 | 0.0 / 0.3667 | 0.0 / 0.3667 |
| single-session-user | 0.0714 / 0.0 | 0.3714 / 0.6286 | 0.4 / 0.6143 | 0.4 / 0.6286 |
| temporal-reasoning | 0.1278 / 0.0 | 0.1429 / 0.7594 | 0.1504 / 0.7895 | 0.1504 / 0.7519 |
temporal-reasoning no_memory - sparse_evidence: sparse-only=9, arm-only=7, p=0.803619.
temporal-reasoning sparse_evidence_sequence - sparse_evidence: sparse-only=6, arm-only=7, p=1.0.
temporal-reasoning sparse_evidence_dated_sequence - sparse_evidence: sparse-only=4, arm-only=5, p=1.0.
knowledge-update no_memory - sparse_evidence: sparse-only=28, arm-only=1, p=0.0.
knowledge-update sparse_evidence_sequence - sparse_evidence: sparse-only=7, arm-only=9, p=0.803619.
knowledge-update sparse_evidence_dated_sequence - sparse_evidence: sparse-only=11, arm-only=12, p=1.0.
Focus McNemar tests (temporal + knowledge-update; BH-FDR family):
- knowledge-update / date_only: n=78, baseline-only=12, candidate-only=12, p=1.0, BH-q=1.0.
- knowledge-update / dated_sequence: n=78, baseline-only=11, candidate-only=12, p=1.0, BH-q=1.0.
- knowledge-update / sequence: n=78, baseline-only=7, candidate-only=9, p=0.803619, BH-q=1.0.
- temporal-reasoning / date_only: n=133, baseline-only=6, candidate-only=5, p=1.0, BH-q=1.0.
- temporal-reasoning / dated_sequence: n=133, baseline-only=4, candidate-only=5, p=1.0, BH-q=1.0.
- temporal-reasoning / sequence: n=133, baseline-only=6, candidate-only=7, p=1.0, BH-q=1.0.
焦点题型来自原始建议；题型内样本较小，未校正 McNemar 仅作探索。
date-only A/B: sparse-only=41, dated-only=32, p=0.349182.

admission sequence/dated_sequence: admitted=23867/23867, sequenced=23867, reasons={'novel': 23867}.
admission sequence/plain: admitted=23864/23867, sequenced=0, reasons={'novel': 23864, 'empty_content': 2, 'redundant': 1}.
admission sequence/sequence: admitted=23867/23867, sequenced=23867, reasons={'novel': 23867}.

admission date-v2/dated: admitted=23867/23867, sequenced=0, reasons={'novel': 23867}.
admission date-v2/plain: admitted=23864/23867, sequenced=0, reasons={'novel': 23864, 'empty_content': 2, 'redundant': 1}.

## Preference embedding calibration

calibrated=False · threshold=None · consensus=0 · positive=0 · negative=0.
缺少 ALIGNED 正例或 VIOLATED/UNRELATED 负例，无法校准。

## Judge human agreement

human agreement=None · judge on consensus=None · verified=False.

## Qwen3-Embedding-0.6B / TEI (1024d)

| Arm | R@1 | R@5 | all gold@5 | MRR | mean ms |
|---|---:|---:|---:|---:|---:|
| sparse | 0.282 | 0.706 | 0.384 | 0.4523 | 152.57 |
| hybrid | 0.708 | 0.942 | 0.702 | 0.8078 | 235.17 |
QA eval-qwen3-4b-qwen-tei-evidence hybrid_evidence: answered=1.0, e2e=0.286, F1=0.2769.
Actual hybrid R@5 evidence split: hit n=471, answer acc=0.3015; miss n=29, answer acc=0.0345, miss e2e=0.0345.
paired vs sparse: sparse-only=25, hybrid-only=60, p=0.000187.
F1 Δ=0.0668, 95% CI [0.0386, 0.0966].

| QA type | sparse e2e | hybrid e2e | hybrid mean F1 | paired p |
|---|---:|---:|---:|---:|
| knowledge-update | 0.3718 | 0.3718 | 0.3487 | 1.0 |
| multi-session | 0.1203 | 0.1429 | 0.1075 | 0.607239 |
| single-session-assistant | 0.3214 | 0.4286 | 0.3376 | 0.109375 |
| single-session-preference | 0.0 | 0.0 | 0.1471 | None |
| single-session-user | 0.3714 | 0.6857 | 0.5932 | 3e-06 |
| temporal-reasoning | 0.1429 | 0.1729 | 0.2414 | 0.289062 |

### Same Qwen hybrid evidence, forced answer (120 stratified tasks)

| Label | e2e acc | mean F1 | hit n / answer acc | miss n / answer acc |
|---|---:|---:|---:|---:|
| qwen-hybrid-4b-forced | 0.3333 | 0.3312 | 107 / 0.3645 | 13 / 0.0769 |
| qwen-hybrid-8b-forced | 0.3083 | 0.3972 | 107 / 0.3458 | 13 / 0.0 |
| qwen-hybrid-14b-forced | 0.3083 | 0.3563 | 107 / 0.3458 | 13 / 0.0 |
| qwen-hybrid-32b-forced | 0.3917 | 0.3973 | 107 / 0.4393 | 13 / 0.0 |

qwen-hybrid-8b-forced vs qwen-hybrid-4b-forced: accuracy Δ=-0.025, F1 Δ=0.066, p=0.607239, same-evidence-SHA=True.

qwen-hybrid-14b-forced vs qwen-hybrid-4b-forced: accuracy Δ=-0.025, F1 Δ=0.0251, p=0.629059, same-evidence-SHA=True.

qwen-hybrid-32b-forced vs qwen-hybrid-4b-forced: accuracy Δ=0.0584, F1 Δ=0.0661, p=0.118469, same-evidence-SHA=True.

pair qwen-hybrid-8b-forced vs qwen-hybrid-4b-forced: candidate-only=6, baseline-only=9, p=0.607239; F1 Δ=0.066 95% CI [-0.0001, 0.1343] same-prompt-delivery=False; (exploratory, no multiplicity correction).

pair qwen-hybrid-14b-forced vs qwen-hybrid-4b-forced: candidate-only=7, baseline-only=10, p=0.629059; F1 Δ=0.0251 95% CI [-0.0339, 0.0845] same-prompt-delivery=False; (exploratory, no multiplicity correction).

pair qwen-hybrid-32b-forced vs qwen-hybrid-4b-forced: candidate-only=11, baseline-only=4, p=0.118469; F1 Δ=0.0661 95% CI [-0.0044, 0.1339] same-prompt-delivery=False; (exploratory, no multiplicity correction).

pair qwen-hybrid-14b-forced vs qwen-hybrid-8b-forced: candidate-only=7, baseline-only=7, p=1.0; F1 Δ=-0.041 95% CI [-0.097, 0.0153] same-prompt-delivery=True; (exploratory, no multiplicity correction).

pair qwen-hybrid-32b-forced vs qwen-hybrid-8b-forced: candidate-only=11, baseline-only=1, p=0.006348; F1 Δ=0.0001 95% CI [-0.0583, 0.0608] same-prompt-delivery=True; (exploratory, no multiplicity correction).

pair qwen-hybrid-32b-forced vs qwen-hybrid-14b-forced: candidate-only=11, baseline-only=1, p=0.006348; F1 Δ=0.041 95% CI [-0.0175, 0.0994] same-prompt-delivery=True; (exploratory, no multiplicity correction).
4B Qwen hybrid vs sparse on these 120 tasks: sparse-only=9, hybrid-only=15, p=0.307456.

### Qwen prompt/output-budget diagnostics (not model-capability pairs)

| Label | model | prompt | embedded | e2e | mean F1 | truncated |
|---|---|---|---:|---:|---:|---:|
| qwen-hybrid-4b-embedded-forced | dmsa-eval-qwen3:4b | answer_anyway | True | 0.35 | 0.3216 | 116/120 @ 128 |
| qwen-hybrid-qwen3-4b-forced | qwen3:4b | answer_anyway | False | 0.0333 | 0.0781 | 120/120 @ 128 |
| qwen3-4b-chat-role-512 | qwen3:4b | answer_anyway | False | 0.0333 | 0.0781 | 73/120 @ 512 |
标准 qwen3:4b 的 128/512-token 运行均有推理截断；embedded dmsa-eval 4B 只作提示送达诊断，均不进入主跨尺寸配对。

### Same 500 Qwen hybrid evidence, user-only forced answer (free generation)

| Label | model | delivery | e2e | F1 | errors | truncated | empty | UNKNOWN |
|---|---|---|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-4b-user-only-forced | dmsa-eval-qwen3:4b | embedded_user_only | 0.276 | 0.2701 | 0 | 482/500 @ 128 | 0 | 10 |
| qwen-hybrid-32b-user-only-forced | qwen3:32b | embedded_user_only | 0.3 | 0.3719 | 0 | 0/500 @ 128 | 0 | 26 |
UNKNOWN gate qwen-hybrid-4b-user-only-forced: n=10, correct-on-miss=2, false-on-hit=8, P=0.2, R=0.069, answer-on-miss=0.931, empty-on-miss=0.
UNKNOWN gate qwen-hybrid-32b-user-only-forced: n=26, correct-on-miss=6, false-on-hit=20, P=0.2308, R=0.2069, answer-on-miss=0.7931, empty-on-miss=0.

pair qwen-hybrid-32b-user-only-forced vs qwen-hybrid-4b-user-only-forced: candidate-only=33, baseline-only=21, p=0.133674; F1 Δ=0.1018 95% CI [0.0734, 0.1332]; same-delivery=True, same-system-SHA=True, same-max-tokens=True, same-num-ctx=True.

By question type (first two runs; exploratory, uncorrected):
- knowledge-update: n=78, baseline-only=5, candidate-only=14, p=0.063568.
- multi-session: n=133, baseline-only=6, candidate-only=9, p=0.607239.
- single-session-assistant: n=56, baseline-only=0, candidate-only=6, p=0.03125.
- single-session-preference: n=30, baseline-only=0, candidate-only=0, p=None.
- single-session-user: n=70, baseline-only=2, candidate-only=0, p=0.5.
- temporal-reasoning: n=133, baseline-only=8, candidate-only=4, p=0.387695.
same-evidence-SHA=True, same-system-prompt-SHA=True, same-max-tokens=True, same-num-ctx=True, same-stop-newline=True, record-counts=[500], errors=0. 探索性配对未做多重比较校正。
WARNING: 各模型达到输出上限的比例不同；F1/全文差异不能直接解释为纯推理能力。

### Same 500 Qwen hybrid evidence, user-only forced answer (stop at newline)

| Label | model | delivery | e2e | F1 | errors | truncated | empty | UNKNOWN |
|---|---|---|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-4b-user-only-stop-newline | dmsa-eval-qwen3:4b | embedded_user_only | 0.27 | 0.2686 | 0 | 5/500 @ 128 | 15 | 10 |
| qwen-hybrid-8b-user-only-stop-newline | qwen3:8b | embedded_user_only | 0.244 | 0.3529 | 0 | 0/500 @ 128 | 0 | 46 |
| qwen-hybrid-14b-user-only-stop-newline | qwen3:14b | embedded_user_only | 0.264 | 0.3208 | 0 | 0/500 @ 128 | 0 | 134 |
| qwen-hybrid-32b-user-only-stop-newline | qwen3:32b | embedded_user_only | 0.3 | 0.3717 | 0 | 0/500 @ 128 | 0 | 26 |
UNKNOWN gate qwen-hybrid-4b-user-only-stop-newline: n=10, correct-on-miss=2, false-on-hit=8, P=0.2, R=0.069, answer-on-miss=0.931, empty-on-miss=0.
UNKNOWN gate qwen-hybrid-8b-user-only-stop-newline: n=46, correct-on-miss=10, false-on-hit=36, P=0.2174, R=0.3448, answer-on-miss=0.6552, empty-on-miss=0.
UNKNOWN gate qwen-hybrid-14b-user-only-stop-newline: n=134, correct-on-miss=15, false-on-hit=119, P=0.1119, R=0.5172, answer-on-miss=0.4828, empty-on-miss=0.
UNKNOWN gate qwen-hybrid-32b-user-only-stop-newline: n=26, correct-on-miss=6, false-on-hit=20, P=0.2308, R=0.2069, answer-on-miss=0.7931, empty-on-miss=0.

pair qwen-hybrid-8b-user-only-stop-newline vs qwen-hybrid-4b-user-only-stop-newline: candidate-only=18, baseline-only=31, p=0.085433; F1 Δ=0.0844 95% CI [0.0546, 0.1137]; same-delivery=True, same-system-SHA=True, same-max-tokens=True, same-num-ctx=True.

pair qwen-hybrid-14b-user-only-stop-newline vs qwen-hybrid-4b-user-only-stop-newline: candidate-only=23, baseline-only=26, p=0.77545; F1 Δ=0.0522 95% CI [0.0224, 0.0844]; same-delivery=True, same-system-SHA=True, same-max-tokens=True, same-num-ctx=True.

pair qwen-hybrid-32b-user-only-stop-newline vs qwen-hybrid-4b-user-only-stop-newline: candidate-only=36, baseline-only=21, p=0.062737; F1 Δ=0.1031 95% CI [0.0744, 0.1351]; same-delivery=True, same-system-SHA=True, same-max-tokens=True, same-num-ctx=True.

pair qwen-hybrid-14b-user-only-stop-newline vs qwen-hybrid-8b-user-only-stop-newline: candidate-only=23, baseline-only=13, p=0.132498; F1 Δ=-0.0322 95% CI [-0.0552, -0.0093]; same-delivery=True, same-system-SHA=True, same-max-tokens=True, same-num-ctx=True.

pair qwen-hybrid-32b-user-only-stop-newline vs qwen-hybrid-8b-user-only-stop-newline: candidate-only=36, baseline-only=8, p=2.5e-05; F1 Δ=0.0188 95% CI [-0.0045, 0.043]; same-delivery=True, same-system-SHA=True, same-max-tokens=True, same-num-ctx=True.

pair qwen-hybrid-32b-user-only-stop-newline vs qwen-hybrid-14b-user-only-stop-newline: candidate-only=26, baseline-only=8, p=0.002935; F1 Δ=0.0509 95% CI [0.0279, 0.0758]; same-delivery=True, same-system-SHA=True, same-max-tokens=True, same-num-ctx=True.

By question type (first two runs; exploratory, uncorrected):
- knowledge-update: n=78, baseline-only=8, candidate-only=9, p=1.0.
- multi-session: n=133, baseline-only=9, candidate-only=5, p=0.42395.
- single-session-assistant: n=56, baseline-only=0, candidate-only=2, p=0.5.
- single-session-preference: n=30, baseline-only=0, candidate-only=0, p=None.
- single-session-user: n=70, baseline-only=5, candidate-only=0, p=0.0625.
- temporal-reasoning: n=133, baseline-only=9, candidate-only=2, p=0.06543.
same-evidence-SHA=True, same-system-prompt-SHA=True, same-max-tokens=True, same-num-ctx=True, same-stop-newline=True, record-counts=[500], errors=0. 探索性配对未做多重比较校正。
WARNING: 各模型达到输出上限的比例不同；F1/全文差异不能直接解释为纯推理能力。

### 4B answer-budget diagnostic: sparse_evidence (512 tokens, not the main 128-token runs)

| Arm | n | e2e acc | mean F1 | truncated@512 | Δacc p | F1 Δ [95% CI] |
|---|---:|---:|---:|---:|---:|---:|
| hybrid_evidence | 0 | 0.3333 | 0.3312 | 112 | no pair | no pair |
| sparse_evidence | 120 | 0.2833 | 0.2347 | 110 | None | 0.0 [0.0, 0.0] |

> sparse_evidence evidence subset: verified 120/120 exact text matches. 只有 paired_cases>0 且 evidence_subset.status=verified 才可称同证据配对；整文件 SHA 不同不代表指定 arm 的证据不同。

### 4B answer-budget diagnostic: hybrid_evidence (512 tokens, not the main 128-token runs)

| Arm | n | e2e acc | mean F1 | truncated@512 | Δacc p | F1 Δ [95% CI] |
|---|---:|---:|---:|---:|---:|---:|
| hybrid_evidence | 120 | 0.3333 | 0.3312 | 112 | None | 0.0 [0.0, 0.0] |

> hybrid_evidence evidence subset: verified 120/120 exact text matches. 只有 paired_cases>0 且 evidence_subset.status=verified 才可称同证据配对；整文件 SHA 不同不代表指定 arm 的证据不同。

## Gold-session oracle context — NOT DEPLOYABLE

> 使用 answer_session_ids；不是完美片段级 oracle，也不是生产可部署臂。

| Label | n | errors | e2e acc | mean F1 |
|---|---:|---:|---:|---:|
| qwen3-4b-oracle-gold-session | 120 | 0 | 0.1833 | 0.194 |

answer extraction: first-line=0.1833, tail=0.0917, full-raw upper bound=0.225, truncated@128=119/120.

vs sparse (dmsa-eval-qwen3:4b) on 120 tasks: sparse-only=24, oracle-only=12, p=0.065245; F1 Δ=-0.0407 95% CI [-0.1057, 0.0239].

## Gold-filtered chunk oracle — NOT DEPLOYABLE

> 使用 answer_session_ids；不是完美片段级 oracle，也不是生产可部署臂。

| Label | n | errors | e2e acc | mean F1 |
|---|---:|---:|---:|---:|
| qwen3-4b-oracle-gold-chunk | 120 | 0 | 0.3583 | 0.2918 |

answer extraction: first-line=0.3583, tail=0.1, full-raw upper bound=0.4083, truncated@128=111/120.

candidate_k=50, rows without gold chunk=6/120, retained gold chunks=432.

vs sparse (dmsa-eval-qwen3:4b) on 120 tasks: sparse-only=8, oracle-only=17, p=0.107752; F1 Δ=0.0571 95% CI [-0.0054, 0.1214].

## Objective completion audit

| # | Action | Status | Remaining |
|---:|---|---|---|
| 1 | 会话日期 + 写入序号时间坐标 A/B | `completed_no_significant_substring_gain` | 日期单臂 p=0.349182；两个焦点题型共 6 个比较，BH-FDR<0.05=False；序号 p=0.620145，日期+序号 p=1.0；sequence F1 Δ=0.0231，95% CI [-0.0006, 0.048]，均为探索性分析；日期单臂与 admission 已从 v2 同行结果重算，未改默认值。 |
| 2 | abstain gate 与弃答精确率/召回率 | `evaluated_zero_error_points_have_large_accuracy_cost` | 门已接入评测 qa_runner；仓库没有内置回答 Agent，MCP 只返回证据，外部生产 Agent 的强制 UNKNOWN 需各集成另行接入。coverage 与 top1 分数门单独使用时未找到同时保持 e2e 并把未命中错误代理降为 0 的可部署点；sparse strict+coverage+score 全 OR 的反事实组合已把未命中实质错误降为 0，但 e2e=0.072 且损失 33 个正确 hit 答案，不能称为保持准确率的部署方案；native floor 门几乎不触发。精确阈值前沿：sparse 零未命中作答需弃答 500/500、e2e=0.0；Qwen hybrid 需弃答 429/500、e2e=0.056。strict-embedded 提示在 500 题上把未命中作答降到 18/147，但未归零，且误弃 197 个 hit；它是提示层对照，不等同于规则门或人工编造率审计。qwen-hybrid-4b-user-only-stop-newline: coverage+UNKNOWN 未命中实质作答 14、e2e=0.25；score+UNKNOWN 未命中实质作答 9、e2e=0.162；qwen-hybrid-8b-user-only-stop-newline: coverage+UNKNOWN 未命中实质作答 9、e2e=0.228；score+UNKNOWN 未命中实质作答 6、e2e=0.15；qwen-hybrid-14b-user-only-stop-newline: coverage+UNKNOWN 未命中实质作答 8、e2e=0.25；score+UNKNOWN 未命中实质作答 4、e2e=0.16；qwen-hybrid-32b-user-only-stop-newline: coverage+UNKNOWN 未命中实质作答 11、e2e=0.282；score+UNKNOWN 未命中实质作答 8、e2e=0.184。sparse strict-embedded 再加覆盖度门：未命中实质作答 6、e2e=0.136、正确 hit 答案损失=1；coverage+score+UNKNOWN 全 OR：未命中实质作答 0、e2e=0.072、正确 hit 答案损失=33。dmsa-eval-qwen3:4b 的 prompt-only Modelfile 会丢弃 system role；其旧默认/强制/先验结果不能解释为指令遵循对照。oracle 不可部署；也没有人工事实性编造审计。 |
| 3 | 偏好题规则 → embedding → judge 三级判分 | `automated_levels_done_human_validation_pending` | preference-human-v1 已于 2026-12-07 经用户确认；当前双标进度 left=0/30、right=0/30，必须覆盖全部 case 且双 90% 才采信；部分一致率只作诊断。 |
| 4 | 固定证据的 4B/8B/14B/32B 与无记忆先验对照 | `completed_local_models` | 本地模型范围以 models 列表为准；未提供外部 OpenAI 兼容端点，不能据此推断更强外部模型表现。dmsa-eval-qwen3:4b 旧默认/强制/先验 run 的 system 被 prompt-only 模板丢弃，相关比较只代表无 system 生成；embedded 4B 控制臂在目标 2 单独报告。Qwen hybrid 另补标准 qwen3:4b chat-role 基线；跨尺寸配对必须同时看 same_prompt_delivery 与 same_system_prompt_sha256，不能把 dropped/chat_role/embedded_plus_chat_role/embedded_user_only 混为纯模型效应。500 题 user-only 对照见 user_only_500_models：32B vs 4B substring p=0.133674，F1 Δ=0.1018 CI [0.0734,0.1332]；但 4B 482/500 触及 128-token 上限而 32B 0/500，F1 差异受截断/抽取混淆。首行停止 500 题四尺寸对照另列：4B/8B/14B/32B e2e=0.270/0.244/0.264/0.300；32B vs 4B p=0.062737、vs 8B p=2.5e-05、vs 14B p=0.002935，均为未校正探索性比较。全文匹配上界另列，不能当首行准确率。hit 仅表示任一 gold 会话进入 top-5，条件准确率不是完美检索上限；两种 oracle 都不可部署，chunk 受 top-50 候选池限制。 |
| 5 | CUDA TEI / Qwen3-Embedding hybrid 臂 | `completed` | 数字是本地代理指标；nomic 与 Qwen3 嵌入臂不可混为同一检索配置。 |
| 6 | 偏好槽位 + 极性 + 有效区间 + 置信度投影层 | `deferred_as_instructed_after_baselines` | 本轮未改 L1；是否实施需基于 1–5 的已验证基线另行决策。 |

## Notes

- 日期坐标 A/B 未带来显著 substring 准确率提升（v2 McNemar p=0.349）。
- 覆盖度门降低未命中作答与 substring 错误代理，但 e2e 下降；safe outcome（答对 + 未命中正确弃答）单列，不与准确率或人工事实性编造审计混称。
- 偏好规则/embedding 用完整 answer_raw；旧首行值保留在 *_first_line。
- 序号 A/B no_memory - sparse_evidence: p=0.0, sparse-only=87, arm-only=16；按题型结果见 sequence_ab。
- 序号 A/B sparse_evidence_sequence - sparse_evidence: p=0.620145, sparse-only=30, arm-only=35；按题型结果见 sequence_ab。
- 序号 A/B sparse_evidence_dated_sequence - sparse_evidence: p=1.0, sparse-only=35, arm-only=35；按题型结果见 sequence_ab。
- 序号 F1 效应 no_memory: Δ=-0.105, 95% CI [-0.1312, -0.0803]；区间为探索性分析。
- 序号 F1 效应 sparse_evidence_sequence: Δ=0.0231, 95% CI [-0.0006, 0.048]；区间为探索性分析。
- 序号 F1 效应 sparse_evidence_dated_sequence: Δ=-0.0142, 95% CI [-0.0374, 0.0097]；区间为探索性分析。
- sparse_evidence 偏好判分覆盖：实体规则 15/30，内容词规则 30/30，embedding 30/30；三种分母分别报告，内容词覆盖不是语义遵循率。
- judge 未取得双人标注双 90% 一致率，不采信、不进主指标。
- qwen3-4b-prior 无证据先验 e2e=0.0833；用于分离模型先验与记忆贡献，不能与记忆臂的检索召回直接等同。
- qwen3-8b-prior 无证据先验 e2e=0.025；用于分离模型先验与记忆贡献，不能与记忆臂的检索召回直接等同。
- official_score 恒为 null。
- 32B vs qwen-hybrid-4b-forced: 正确率 Δ=0.0584, p=0.118469, F1 Δ=0.0661 95% CI [-0.0044, 0.1339]；探索性两两比较未做多重比较校正，不能据此宣称全面优于 4B/14B。两者 system 送达方式不同，也不能解释为纯模型效应。
- 32B vs qwen-hybrid-8b-forced: 正确率 Δ=0.0834, p=0.006348, F1 Δ=0.0001 95% CI [-0.0583, 0.0608]；探索性两两比较未做多重比较校正，不能据此宣称全面优于 4B/14B。
- 32B vs qwen-hybrid-14b-forced: 正确率 Δ=0.0834, p=0.006348, F1 Δ=0.041 95% CI [-0.0175, 0.0994]；探索性两两比较未做多重比较校正，不能据此宣称全面优于 4B/14B。
- dmsa-eval-qwen3:4b 的 prompt-only 模板会丢弃 system role；其旧 4B 默认/强制/先验结果不能解释为指令遵循对照，embedded 控制臂单独报告。
- 500 题 strict-embedded：abstain=0.652, e2e=0.138, answer-on-miss=0.1224, wrong-on-miss(proxy)=0.1224, P/R=0.3957/0.8776；未命中标签是 gold-session 代理，不是人工编造率。
- 500 题 strict vs forced-embedded：baseline-only=31, strict-only=1, p=0.0, n=500。
