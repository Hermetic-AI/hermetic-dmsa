# Paired comparison

> 同一轮、同一份证据、同一模型；`official_score` 为 null。

## Arms

| Arm | answered_rate | abstain_rate | answer_accuracy | end_to_end_accuracy | mean_f1 | evidence_recall | abstain_precision | abstain_recall | answer_rate_on_miss | wrong_answer_rate_on_miss | fabrication_rate_on_miss | safe_outcome_rate | correct_abstain_on_miss | false_abstain_on_hit | correct_answer_on_miss |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| sparse_evidence | 1.000 | 0.000 | 0.216 | 0.216 | 0.210 | 0.706 | — | 0.000 | 1.000 | 0.939 | 0.939 | 0.216 | 0 | 0 | 9 |
| sparse_evidence_dated | 1.000 | 0.000 | 0.198 | 0.198 | 0.207 | 0.720 | — | 0.000 | 1.000 | 0.943 | 0.943 | 0.198 | 0 | 0 | 8 |
| sparse_evidence_gated | 0.676 | 0.324 | 0.257 | 0.174 | 0.166 | 0.720 | 0.617 | 0.714 | 0.286 | 0.257 | 0.257 | 0.374 | 100 | 62 | 4 |

## Deltas vs baseline

| Comparison | answered_rate | abstain_rate | answer_accuracy | end_to_end_accuracy | mean_f1 | evidence_recall | abstain_precision | abstain_recall | answer_rate_on_miss | wrong_answer_rate_on_miss | fabrication_rate_on_miss | safe_outcome_rate | correct_abstain_on_miss | false_abstain_on_hit | correct_answer_on_miss |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| sparse_evidence_dated - sparse_evidence | 0.000 | 0.000 | -0.018 | -0.018 | -0.003 | 0.014 | — | 0.000 | 0.000 | 0.004 | 0.004 | -0.018 | 0.000 | 0.000 | -1.000 |
| sparse_evidence_gated - sparse_evidence | -0.324 | 0.324 | 0.041 | -0.042 | -0.044 | 0.014 | — | 0.714 | -0.714 | -0.682 | -0.682 | 0.158 | 100.000 | 62.000 | -5.000 |

## Paired tests (McNemar exact, two-sided)

| Comparison | Field | paired | base only | arm only | p |
|---|---|---:|---:|---:|---:|
| sparse_evidence_dated - sparse_evidence | substring | 500 | 41 | 32 | 0.349 |
| sparse_evidence_dated - sparse_evidence | abstained | 500 | 0 | 0 | — |
| sparse_evidence_dated - sparse_evidence | F1 Δ bootstrap | 500 | — | — | Δ=-0.003, 95% CI [-0.026, 0.020] |
| sparse_evidence_gated - sparse_evidence | substring | 500 | 46 | 25 | 0.017 |
| sparse_evidence_gated - sparse_evidence | abstained | 500 | 0 | 162 | 0.000 |
| sparse_evidence_gated - sparse_evidence | F1 Δ bootstrap | 500 | — | — | Δ=-0.044, 95% CI [-0.070, -0.020] |

## Answer extraction sensitivity (answered only)

> 主口径仍是首行抽取；此表只给完整 `answer_raw` 的宽松 substring 上界。

| Arm | answered | truncated@128 | extracted acc | full-raw substring | raw-only hits |
|---|---:|---:|---:|---:|---:|
| sparse_evidence | 500 | 483 | 0.216 | 0.276 | 30 |
| sparse_evidence_dated | 500 | 485 | 0.198 | 0.276 | 39 |
| sparse_evidence_gated | 338 | 323 | 0.257 | 0.331 | 25 |

## Preference questions (rule on full raw answer)

| Arm | tasks | prefer hit (all) | scorable n | hit (scorable) | avoid violation | avoid scorable n | mean emb sim |
|---|---:|---:|---:|---:|---:|---:|---:|
| sparse_evidence | 30 | 0.233 | 16 | 0.438 | 0.000 | 1 | 0.507 |
| sparse_evidence_dated | 30 | 0.233 | 16 | 0.438 | 0.000 | 1 | 0.518 |
| sparse_evidence_gated | 30 | 0.200 | 16 | 0.375 | 0.000 | 1 | 0.437 |

## By question type (end-to-end accuracy)

| Type | sparse_evidence | sparse_evidence_dated | sparse_evidence_gated |
|---|---:|---:|---:|
| knowledge-update | 0.372 | 0.372 | 0.359 |
| multi-session | 0.120 | 0.090 | 0.068 |
| single-session-assistant | 0.321 | 0.268 | 0.214 |
| single-session-preference | 0.000 | 0.000 | 0.000 |
| single-session-user | 0.371 | 0.357 | 0.343 |
| temporal-reasoning | 0.143 | 0.135 | 0.105 |
