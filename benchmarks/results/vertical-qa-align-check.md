# Vertical memory evaluation — LongMemEval end-to-end QA

> 本地模型 + 确定性判分（substring / token-F1），不是官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 3 · Errors: 0 · Gate coverage ≥ 0.5
Dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`

## Overall

| Arm | Tasks | answered | abstain | answer acc | e2e acc | evidence recall | abstain P | abstain R | fab on miss | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| sparse_evidence | 3 | 1.000 | 0.000 | 0.333 | 0.333 | 0.667 | — | 0.000 | 1.000 | 5.040 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall |
|---|---|---:|---:|---:|---:|
| single-session-user | sparse_evidence | 3 | 0.333 | 0.333 | 0.667 |
