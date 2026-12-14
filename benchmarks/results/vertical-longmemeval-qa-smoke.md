# Vertical memory evaluation — LongMemEval end-to-end QA

> 本地模型 + 确定性判分（substring / token-F1），不是官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 3 · Errors: 0
Dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`

## Overall

| Arm | Tasks | substring acc | mean F1 | evidence recall | mean s | mean prompt tokens |
|---|---:|---:|---:|---:|---:|---:|
| no_memory | 3 | 0.000 | 0.008 | 0.000 | 1.90 | 14 |
| sparse_evidence | 3 | 0.333 | 0.035 | 0.667 | 2.52 | 1487 |
| recency_evidence | 3 | 0.000 | 0.000 | 0.333 | 2.52 | 1372 |

## By question type

| Type | Arm | Tasks | substring acc | mean F1 |
|---|---|---:|---:|---:|
| single-session-user | no_memory | 3 | 0.000 | 0.008 |
| single-session-user | sparse_evidence | 3 | 0.333 | 0.035 |
| single-session-user | recency_evidence | 3 | 0.000 | 0.000 |
