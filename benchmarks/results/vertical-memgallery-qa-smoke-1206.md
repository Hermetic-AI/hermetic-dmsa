# Vertical memory evaluation — mem_gallery end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 20 · Errors: 0 · Judge: True · CJK scoring: False
Dataset: `F:\ds\hf\Ethan-Bei__Mem-Gallery\data\dialog`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 20 | 1.000 | 0.000 | 0.000 | 0.045 | 0.000 | 0.450 | — | 1.440 |
| sparse_evidence | 20 | 1.000 | 0.100 | 0.100 | 0.132 | 0.500 | 0.412 | — | 1.750 |
| recency_evidence | 20 | 1.000 | 0.000 | 0.000 | 0.061 | 0.000 | 0.421 | — | 2.110 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| gallery-AR | no_memory | 4 | 0.000 | 0.000 | 0.000 | 0.500 | — |
| gallery-AR | sparse_evidence | 4 | 0.000 | 0.000 | 0.000 | 0.750 | — |
| gallery-AR | recency_evidence | 4 | 0.000 | 0.000 | 0.000 | 0.750 | — |
| gallery-CD | no_memory | 3 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| gallery-CD | sparse_evidence | 3 | 0.333 | 0.333 | 0.667 | — | — |
| gallery-CD | recency_evidence | 3 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| gallery-FR | no_memory | 6 | 0.000 | 0.000 | 0.000 | 0.500 | — |
| gallery-FR | sparse_evidence | 6 | 0.167 | 0.167 | 0.667 | 0.333 | — |
| gallery-FR | recency_evidence | 6 | 0.000 | 0.000 | 0.000 | 0.500 | — |
| gallery-MR | no_memory | 3 | 0.000 | 0.000 | 0.000 | 0.000 | — |
| gallery-MR | sparse_evidence | 3 | 0.000 | 0.000 | 0.333 | 0.333 | — |
| gallery-MR | recency_evidence | 3 | 0.000 | 0.000 | 0.000 | 0.000 | — |
| gallery-TR | no_memory | 1 | 0.000 | 0.000 | 0.000 | 0.000 | — |
| gallery-TR | sparse_evidence | 1 | 0.000 | 0.000 | 1.000 | 0.000 | — |
| gallery-TR | recency_evidence | 1 | 0.000 | 0.000 | 0.000 | 0.000 | — |
| gallery-VS | no_memory | 3 | 0.000 | 0.000 | 0.000 | 0.333 | — |
| gallery-VS | sparse_evidence | 3 | 0.000 | 0.000 | 0.667 | 0.333 | — |
| gallery-VS | recency_evidence | 3 | 0.000 | 0.000 | 0.000 | 0.000 | — |
