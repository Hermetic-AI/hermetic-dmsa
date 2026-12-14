# Vertical memory evaluation — LongMemEval end-to-end QA

> 本地模型 + 确定性判分（substring / token-F1），不是官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 500 · Errors: 0
Dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`

## Overall

| Arm | Tasks | substring acc | mean F1 | evidence recall | mean s | mean prompt tokens |
|---|---:|---:|---:|---:|---:|---:|
| no_memory | 500 | 0.070 | 0.103 | 0.000 | 3.61 | 22 |
| sparse_evidence | 500 | 0.226 | 0.223 | 0.724 | 4.40 | 1358 |
| recency_evidence | 500 | 0.090 | 0.131 | 0.254 | 4.60 | 1396 |

## By question type

| Type | Arm | Tasks | substring acc | mean F1 |
|---|---|---:|---:|---:|
| knowledge-update | no_memory | 78 | 0.026 | 0.064 |
| knowledge-update | sparse_evidence | 78 | 0.397 | 0.327 |
| knowledge-update | recency_evidence | 78 | 0.167 | 0.145 |
| multi-session | no_memory | 133 | 0.060 | 0.045 |
| multi-session | sparse_evidence | 133 | 0.113 | 0.105 |
| multi-session | recency_evidence | 133 | 0.075 | 0.061 |
| single-session-assistant | no_memory | 56 | 0.054 | 0.124 |
| single-session-assistant | sparse_evidence | 56 | 0.321 | 0.274 |
| single-session-assistant | recency_evidence | 56 | 0.089 | 0.160 |
| single-session-preference | no_memory | 30 | 0.000 | 0.140 |
| single-session-preference | sparse_evidence | 30 | 0.000 | 0.141 |
| single-session-preference | recency_evidence | 30 | 0.000 | 0.134 |
| single-session-user | no_memory | 70 | 0.071 | 0.097 |
| single-session-user | sparse_evidence | 70 | 0.429 | 0.337 |
| single-session-user | recency_evidence | 70 | 0.043 | 0.072 |
| temporal-reasoning | no_memory | 133 | 0.128 | 0.171 |
| temporal-reasoning | sparse_evidence | 133 | 0.143 | 0.217 |
| temporal-reasoning | recency_evidence | 133 | 0.105 | 0.211 |
