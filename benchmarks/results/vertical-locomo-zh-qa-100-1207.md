# Vertical memory evaluation — locomo end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 100 · Errors: 0 · Judge: True · CJK scoring: True
Dataset: `F:\ds\hf\justis-xu__memory-eval-zh\locomo\locomo10_zh.json`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 100 | 1.000 | 0.000 | 0.000 | 0.085 | 0.000 | 0.540 | — | 1.440 |
| sparse_evidence | 100 | 1.000 | 0.070 | 0.070 | 0.165 | 0.780 | 0.732 | — | 1.650 |
| recency_evidence | 100 | 1.000 | 0.060 | 0.060 | 0.103 | 0.230 | 0.694 | — | 3.200 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| locomo-cat1 | no_memory | 14 | 0.000 | 0.000 | 0.000 | 0.615 | — |
| locomo-cat1 | sparse_evidence | 14 | 0.000 | 0.000 | 0.571 | 0.700 | — |
| locomo-cat1 | recency_evidence | 14 | 0.000 | 0.000 | 0.357 | 0.643 | — |
| locomo-cat2 | no_memory | 16 | 0.000 | 0.000 | 0.000 | 0.200 | — |
| locomo-cat2 | sparse_evidence | 16 | 0.000 | 0.000 | 0.812 | 0.533 | — |
| locomo-cat2 | recency_evidence | 16 | 0.000 | 0.000 | 0.062 | 0.643 | — |
| locomo-cat3 | no_memory | 5 | 0.000 | 0.000 | 0.000 | 0.600 | — |
| locomo-cat3 | sparse_evidence | 5 | 0.000 | 0.000 | 0.600 | 0.500 | — |
| locomo-cat3 | recency_evidence | 5 | 0.000 | 0.000 | 0.200 | 0.333 | — |
| locomo-cat4 | no_memory | 42 | 0.000 | 0.000 | 0.000 | 0.500 | — |
| locomo-cat4 | sparse_evidence | 42 | 0.167 | 0.167 | 0.857 | 0.795 | — |
| locomo-cat4 | recency_evidence | 42 | 0.143 | 0.143 | 0.214 | 0.692 | — |
| locomo-cat5 | no_memory | 23 | 0.000 | 0.000 | 0.000 | 0.929 | — |
| locomo-cat5 | sparse_evidence | 23 | 0.000 | 0.000 | 0.783 | 0.857 | — |
| locomo-cat5 | recency_evidence | 23 | 0.000 | 0.000 | 0.304 | 0.867 | — |
