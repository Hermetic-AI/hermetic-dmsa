# Vertical memory evaluation — longmemeval end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 20 · Errors: 0 · Judge: True · CJK scoring: True
Dataset: `F:\ds\hf\justis-xu__memory-eval-zh\longmemeval-s\longmemeval_s_cleaned_zh.json`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 20 | 1.000 | 0.050 | 0.050 | 0.035 | 0.000 | 0.583 | — | 8.460 |
| sparse_evidence | 20 | 1.000 | 0.400 | 0.400 | 0.497 | 0.800 | 0.882 | — | 9.250 |
| recency_evidence | 20 | 1.000 | 0.000 | 0.000 | 0.151 | 0.200 | 0.400 | — | 8.390 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| single-session-user | no_memory | 20 | 0.050 | 0.050 | 0.000 | 0.583 | — |
| single-session-user | sparse_evidence | 20 | 0.400 | 0.400 | 0.800 | 0.882 | — |
| single-session-user | recency_evidence | 20 | 0.000 | 0.000 | 0.200 | 0.400 | — |
