# Vertical memory evaluation — locomo end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 100 · Errors: 0 · Judge: True · CJK scoring: False
Dataset: `F:\ds\hf\justis-xu__memory-eval-zh\locomo\locomo10.json`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 100 | 1.000 | 0.030 | 0.030 | 0.073 | 0.000 | 0.536 | — | 1.490 |
| sparse_evidence | 100 | 1.000 | 0.070 | 0.070 | 0.093 | 0.570 | 0.564 | — | 1.720 |
| recency_evidence | 100 | 1.000 | 0.050 | 0.050 | 0.071 | 0.230 | 0.564 | — | 2.140 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| locomo-cat1 | no_memory | 14 | 0.143 | 0.143 | 0.000 | 0.500 | — |
| locomo-cat1 | sparse_evidence | 14 | 0.000 | 0.000 | 0.500 | 0.462 | — |
| locomo-cat1 | recency_evidence | 14 | 0.071 | 0.071 | 0.357 | 0.571 | — |
| locomo-cat2 | no_memory | 16 | 0.000 | 0.000 | 0.000 | 0.062 | — |
| locomo-cat2 | sparse_evidence | 16 | 0.000 | 0.000 | 0.688 | 0.125 | — |
| locomo-cat2 | recency_evidence | 16 | 0.000 | 0.000 | 0.062 | 0.200 | — |
| locomo-cat3 | no_memory | 5 | 0.000 | 0.000 | 0.000 | 0.600 | — |
| locomo-cat3 | sparse_evidence | 5 | 0.000 | 0.000 | 0.400 | 0.250 | — |
| locomo-cat3 | recency_evidence | 5 | 0.000 | 0.000 | 0.200 | 0.250 | — |
| locomo-cat4 | no_memory | 42 | 0.024 | 0.024 | 0.000 | 0.513 | — |
| locomo-cat4 | sparse_evidence | 42 | 0.167 | 0.167 | 0.571 | 0.625 | — |
| locomo-cat4 | recency_evidence | 42 | 0.095 | 0.095 | 0.214 | 0.625 | — |
| locomo-cat5 | no_memory | 23 | 0.000 | 0.000 | 0.000 | 0.913 | — |
| locomo-cat5 | sparse_evidence | 23 | 0.000 | 0.000 | 0.565 | 0.905 | — |
| locomo-cat5 | recency_evidence | 23 | 0.000 | 0.000 | 0.304 | 0.762 | — |
