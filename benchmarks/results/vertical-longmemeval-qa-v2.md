# Vertical memory evaluation — LongMemEval end-to-end QA

> 本地模型 + 确定性判分（substring / token-F1），不是官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 500 · Errors: 0 · Gate coverage ≥ 0.5
Dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`

## Overall

| Arm | Tasks | answered | abstain | answer acc | e2e acc | evidence recall | abstain P | abstain R | fab on miss | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| sparse_evidence | 500 | 1.000 | 0.000 | 0.216 | 0.216 | 0.706 | — | 0.000 | 1.000 | 2.410 |
| sparse_evidence_dated | 500 | 1.000 | 0.000 | 0.198 | 0.198 | 0.720 | — | 0.000 | 1.000 | 2.470 |
| sparse_evidence_gated | 500 | 0.676 | 0.324 | 0.257 | 0.174 | 0.720 | 0.617 | 0.714 | 0.286 | 1.340 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall |
|---|---|---:|---:|---:|---:|
| knowledge-update | sparse_evidence | 78 | 0.372 | 0.372 | 0.833 |
| knowledge-update | sparse_evidence_dated | 78 | 0.372 | 0.372 | 0.885 |
| knowledge-update | sparse_evidence_gated | 78 | 0.431 | 0.359 | 0.885 |
| multi-session | sparse_evidence | 133 | 0.120 | 0.120 | 0.714 |
| multi-session | sparse_evidence_dated | 133 | 0.090 | 0.090 | 0.729 |
| multi-session | sparse_evidence_gated | 133 | 0.110 | 0.068 | 0.729 |
| single-session-assistant | sparse_evidence | 56 | 0.321 | 0.321 | 0.696 |
| single-session-assistant | sparse_evidence_dated | 56 | 0.268 | 0.268 | 0.714 |
| single-session-assistant | sparse_evidence_gated | 56 | 0.375 | 0.214 | 0.714 |
| single-session-preference | sparse_evidence | 30 | 0.000 | 0.000 | 0.300 |
| single-session-preference | sparse_evidence_dated | 30 | 0.000 | 0.000 | 0.233 |
| single-session-preference | sparse_evidence_gated | 30 | 0.000 | 0.000 | 0.233 |
| single-session-user | sparse_evidence | 70 | 0.371 | 0.371 | 0.629 |
| single-session-user | sparse_evidence_dated | 70 | 0.357 | 0.357 | 0.614 |
| single-session-user | sparse_evidence_gated | 70 | 0.490 | 0.343 | 0.614 |
| temporal-reasoning | sparse_evidence | 133 | 0.143 | 0.143 | 0.759 |
| temporal-reasoning | sparse_evidence_dated | 133 | 0.135 | 0.135 | 0.782 |
| temporal-reasoning | sparse_evidence_gated | 133 | 0.154 | 0.105 | 0.782 |

## Preference questions (rule / embedding)

| Arm | Tasks | prefer hit | avoid violation | mean emb sim | emb ≥ 0.5 |
|---|---:|---:|---:|---:|---:|
| sparse_evidence | 30 | 0.133 | 0.000 | 0.493 | 0.533 |
| sparse_evidence_dated | 30 | 0.100 | 0.000 | 0.491 | 0.500 |
| sparse_evidence_gated | 30 | 0.100 | 0.000 | 0.411 | 0.333 |
