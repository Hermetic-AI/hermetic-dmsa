# Vertical memory evaluation — locomo end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 20 · Errors: 0 · Judge: True · CJK scoring: True
Dataset: `F:\ds\hf\justis-xu__memory-eval-zh\locomo\locomo10_zh.json`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 20 | 1.000 | 0.000 | 0.000 | 0.057 | 0.000 | 0.333 | — | 4.900 |
| sparse_evidence | 20 | 1.000 | 0.000 | 0.000 | 0.123 | 0.400 | 0.316 | — | 5.370 |
| recency_evidence | 20 | 1.000 | 0.000 | 0.000 | 0.071 | 0.000 | 0.684 | — | 7.240 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| locomo-cat1 | no_memory | 8 | 0.000 | 0.000 | 0.000 | 0.143 | — |
| locomo-cat1 | sparse_evidence | 8 | 0.000 | 0.000 | 0.125 | 0.375 | — |
| locomo-cat1 | recency_evidence | 8 | 0.000 | 0.000 | 0.000 | 0.875 | — |
| locomo-cat2 | no_memory | 10 | 0.000 | 0.000 | 0.000 | 0.400 | — |
| locomo-cat2 | sparse_evidence | 10 | 0.000 | 0.000 | 0.600 | 0.300 | — |
| locomo-cat2 | recency_evidence | 10 | 0.000 | 0.000 | 0.000 | 0.556 | — |
| locomo-cat3 | no_memory | 2 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| locomo-cat3 | sparse_evidence | 2 | 0.000 | 0.000 | 0.500 | 0.000 | — |
| locomo-cat3 | recency_evidence | 2 | 0.000 | 0.000 | 0.000 | 0.500 | — |
