# Vertical memory evaluation — LongMemEval end-to-end QA

> 本地模型 + 确定性判分（substring / token-F1），不是官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 500 · Errors: 0 · Gate coverage ≥ 0.5
Dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`

## Overall

| Arm | Tasks | answered | abstain | answer acc | e2e acc | evidence recall | abstain P | abstain R | fab on miss | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 500 | 1.000 | 0.000 | 0.070 | 0.070 | 0.000 | — | 0.000 | 1.000 | 1.440 |
| sparse_evidence | 500 | 1.000 | 0.000 | 0.212 | 0.212 | 0.706 | — | 0.000 | 1.000 | 2.090 |
| sparse_evidence_sequence | 500 | 1.000 | 0.000 | 0.222 | 0.222 | 0.720 | — | 0.000 | 1.000 | 2.110 |
| sparse_evidence_dated_sequence | 500 | 1.000 | 0.000 | 0.212 | 0.212 | 0.708 | — | 0.000 | 1.000 | 2.160 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall |
|---|---|---:|---:|---:|---:|
| knowledge-update | no_memory | 78 | 0.026 | 0.026 | 0.000 |
| knowledge-update | sparse_evidence | 78 | 0.372 | 0.372 | 0.833 |
| knowledge-update | sparse_evidence_sequence | 78 | 0.397 | 0.397 | 0.859 |
| knowledge-update | sparse_evidence_dated_sequence | 78 | 0.385 | 0.385 | 0.833 |
| multi-session | no_memory | 133 | 0.060 | 0.060 | 0.000 |
| multi-session | sparse_evidence | 133 | 0.105 | 0.105 | 0.714 |
| multi-session | sparse_evidence_sequence | 133 | 0.113 | 0.113 | 0.729 |
| multi-session | sparse_evidence_dated_sequence | 133 | 0.105 | 0.105 | 0.729 |
| single-session-assistant | no_memory | 56 | 0.054 | 0.054 | 0.000 |
| single-session-assistant | sparse_evidence | 56 | 0.321 | 0.321 | 0.696 |
| single-session-assistant | sparse_evidence_sequence | 56 | 0.304 | 0.304 | 0.661 |
| single-session-assistant | sparse_evidence_dated_sequence | 56 | 0.250 | 0.250 | 0.661 |
| single-session-preference | no_memory | 30 | 0.000 | 0.000 | 0.000 |
| single-session-preference | sparse_evidence | 30 | 0.000 | 0.000 | 0.300 |
| single-session-preference | sparse_evidence_sequence | 30 | 0.000 | 0.000 | 0.367 |
| single-session-preference | sparse_evidence_dated_sequence | 30 | 0.000 | 0.000 | 0.367 |
| single-session-user | no_memory | 70 | 0.071 | 0.071 | 0.000 |
| single-session-user | sparse_evidence | 70 | 0.371 | 0.371 | 0.629 |
| single-session-user | sparse_evidence_sequence | 70 | 0.400 | 0.400 | 0.614 |
| single-session-user | sparse_evidence_dated_sequence | 70 | 0.400 | 0.400 | 0.629 |
| temporal-reasoning | no_memory | 133 | 0.128 | 0.128 | 0.000 |
| temporal-reasoning | sparse_evidence | 133 | 0.143 | 0.143 | 0.759 |
| temporal-reasoning | sparse_evidence_sequence | 133 | 0.150 | 0.150 | 0.789 |
| temporal-reasoning | sparse_evidence_dated_sequence | 133 | 0.150 | 0.150 | 0.752 |

## Preference questions (rule / embedding, full raw answer)

| Arm | Tasks | prefer hit (all) | prefer hit (scorable) | scorable n | avoid violation (all) | avoid n | mean emb sim | emb ≥ 0.5 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 30 | 0.300 | 0.562 | 16 | 0.000 | 1 | — | — |
| sparse_evidence | 30 | 0.233 | 0.438 | 16 | 0.000 | 1 | — | — |
| sparse_evidence_sequence | 30 | 0.233 | 0.438 | 16 | 0.000 | 1 | — | — |
| sparse_evidence_dated_sequence | 30 | 0.200 | 0.375 | 16 | 0.000 | 1 | — | — |
