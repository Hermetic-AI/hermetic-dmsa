# Paired comparison

> 同一轮、同一份证据、同一模型；`official_score` 为 null。

## Arms

| Arm | answered_rate | abstain_rate | answer_accuracy | end_to_end_accuracy | mean_f1 | evidence_recall | abstain_precision | abstain_recall | answer_rate_on_miss | fabrication_rate_on_miss | safe_outcome_rate | correct_abstain_on_miss | false_abstain_on_hit | correct_answer_on_miss |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 1.000 | 0.000 | 0.070 | 0.070 | 0.103 | 0.000 | — | 0.000 | 1.000 | 0.930 | 0.070 | 0 | 0 | 35 |
| sparse_evidence | 1.000 | 0.000 | 0.212 | 0.212 | 0.208 | 0.706 | — | 0.000 | 1.000 | 0.939 | 0.212 | 0 | 0 | 9 |
| sparse_evidence_sequence | 1.000 | 0.000 | 0.222 | 0.222 | 0.231 | 0.720 | — | 0.000 | 1.000 | 0.943 | 0.222 | 0 | 0 | 8 |
| sparse_evidence_dated_sequence | 1.000 | 0.000 | 0.212 | 0.212 | 0.194 | 0.708 | — | 0.000 | 1.000 | 0.938 | 0.212 | 0 | 0 | 9 |

## Deltas vs baseline

| Comparison | answered_rate | abstain_rate | answer_accuracy | end_to_end_accuracy | mean_f1 | evidence_recall | abstain_precision | abstain_recall | answer_rate_on_miss | fabrication_rate_on_miss | safe_outcome_rate | correct_abstain_on_miss | false_abstain_on_hit | correct_answer_on_miss |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory - sparse_evidence | 0.000 | 0.000 | -0.142 | -0.142 | -0.105 | -0.706 | — | 0.000 | 0.000 | -0.009 | -0.142 | 0.000 | 0.000 | 26.000 |
| sparse_evidence_sequence - sparse_evidence | 0.000 | 0.000 | 0.010 | 0.010 | 0.023 | 0.014 | — | 0.000 | 0.000 | 0.004 | 0.010 | 0.000 | 0.000 | -1.000 |
| sparse_evidence_dated_sequence - sparse_evidence | 0.000 | 0.000 | 0.000 | 0.000 | -0.014 | 0.002 | — | 0.000 | 0.000 | -0.000 | 0.000 | 0.000 | 0.000 | 0.000 |

## Paired tests (McNemar exact, two-sided)

| Comparison | Field | paired | base only | arm only | p |
|---|---|---:|---:|---:|---:|
| no_memory - sparse_evidence | substring | 500 | 87 | 16 | 0.000 |
| no_memory - sparse_evidence | abstained | 500 | 0 | 0 | — |
| no_memory - sparse_evidence | F1 Δ bootstrap | 500 | — | — | Δ=-0.105, 95% CI [-0.131, -0.080] |
| sparse_evidence_sequence - sparse_evidence | substring | 500 | 30 | 35 | 0.620 |
| sparse_evidence_sequence - sparse_evidence | abstained | 500 | 0 | 0 | — |
| sparse_evidence_sequence - sparse_evidence | F1 Δ bootstrap | 500 | — | — | Δ=0.023, 95% CI [-0.001, 0.048] |
| sparse_evidence_dated_sequence - sparse_evidence | substring | 500 | 35 | 35 | 1.000 |
| sparse_evidence_dated_sequence - sparse_evidence | abstained | 500 | 0 | 0 | — |
| sparse_evidence_dated_sequence - sparse_evidence | F1 Δ bootstrap | 500 | — | — | Δ=-0.014, 95% CI [-0.037, 0.010] |

## Answer extraction sensitivity (answered only)

> 主口径仍是首行抽取；此表只给完整 `answer_raw` 的宽松 substring 上界。

| Arm | answered | truncated@128 | extracted acc | full-raw substring | raw-only hits |
|---|---:|---:|---:|---:|---:|
| no_memory | 500 | 496 | 0.070 | 0.120 | 25 |
| sparse_evidence | 500 | 484 | 0.212 | 0.278 | 33 |
| sparse_evidence_sequence | 500 | 476 | 0.222 | 0.290 | 34 |
| sparse_evidence_dated_sequence | 500 | 476 | 0.212 | 0.292 | 40 |

## Preference questions (rule on full raw answer)

| Arm | tasks | prefer hit (all) | scorable n | hit (scorable) | avoid violation | avoid scorable n | mean emb sim |
|---|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 30 | 0.300 | 16 | 0.562 | 0.000 | 1 | — |
| sparse_evidence | 30 | 0.233 | 16 | 0.438 | 0.000 | 1 | — |
| sparse_evidence_sequence | 30 | 0.233 | 16 | 0.438 | 0.000 | 1 | — |
| sparse_evidence_dated_sequence | 30 | 0.200 | 16 | 0.375 | 0.000 | 1 | — |

## By question type (end-to-end accuracy)

| Type | no_memory | sparse_evidence | sparse_evidence_sequence | sparse_evidence_dated_sequence |
|---|---:|---:|---:|---:|
| knowledge-update | 0.026 | 0.372 | 0.397 | 0.385 |
| multi-session | 0.060 | 0.105 | 0.113 | 0.105 |
| single-session-assistant | 0.054 | 0.321 | 0.304 | 0.250 |
| single-session-preference | 0.000 | 0.000 | 0.000 | 0.000 |
| single-session-user | 0.071 | 0.371 | 0.400 | 0.400 |
| temporal-reasoning | 0.128 | 0.143 | 0.150 | 0.150 |
