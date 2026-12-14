# Vertical memory evaluation — mem_gallery end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 100 · Errors: 0 · Judge: True · CJK scoring: False
Dataset: `F:\ds\hf\Ethan-Bei__Mem-Gallery\data\dialog`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 100 | 1.000 | 0.040 | 0.040 | 0.087 | 0.000 | 0.425 | — | 1.440 |
| sparse_evidence | 100 | 1.000 | 0.090 | 0.090 | 0.140 | 0.800 | 0.408 | — | 1.760 |
| recency_evidence | 100 | 1.000 | 0.070 | 0.070 | 0.116 | 0.400 | 0.478 | — | 2.060 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| gallery-AR | no_memory | 15 | 0.000 | 0.000 | 0.000 | 0.500 | — |
| gallery-AR | sparse_evidence | 15 | 0.000 | 0.000 | 0.933 | 0.667 | — |
| gallery-AR | recency_evidence | 15 | 0.000 | 0.000 | 0.467 | 0.846 | — |
| gallery-CD | no_memory | 5 | 0.800 | 0.800 | 0.000 | 0.800 | — |
| gallery-CD | sparse_evidence | 5 | 0.600 | 0.600 | 0.400 | 0.800 | — |
| gallery-CD | recency_evidence | 5 | 0.600 | 0.600 | 0.000 | 0.600 | — |
| gallery-FR | no_memory | 18 | 0.000 | 0.000 | 0.000 | 0.312 | — |
| gallery-FR | sparse_evidence | 18 | 0.222 | 0.222 | 0.833 | 0.412 | — |
| gallery-FR | recency_evidence | 18 | 0.111 | 0.111 | 0.444 | 0.562 | — |
| gallery-KR | no_memory | 6 | 0.000 | 0.000 | 0.000 | 0.333 | — |
| gallery-KR | sparse_evidence | 6 | 0.167 | 0.167 | 1.000 | 0.600 | — |
| gallery-KR | recency_evidence | 6 | 0.000 | 0.000 | 0.167 | 0.667 | — |
| gallery-MR | no_memory | 17 | 0.000 | 0.000 | 0.000 | 0.571 | — |
| gallery-MR | sparse_evidence | 17 | 0.000 | 0.000 | 0.706 | 0.588 | — |
| gallery-MR | recency_evidence | 17 | 0.000 | 0.000 | 0.353 | 0.462 | — |
| gallery-TR | no_memory | 10 | 0.000 | 0.000 | 0.000 | 0.500 | — |
| gallery-TR | sparse_evidence | 10 | 0.100 | 0.100 | 0.900 | 0.200 | — |
| gallery-TR | recency_evidence | 10 | 0.100 | 0.100 | 0.300 | 0.200 | — |
| gallery-TTL | no_memory | 1 | 0.000 | 0.000 | 0.000 | 0.000 | — |
| gallery-TTL | sparse_evidence | 1 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| gallery-TTL | recency_evidence | 1 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| gallery-VR | no_memory | 10 | 0.000 | 0.000 | 0.000 | 0.000 | — |
| gallery-VR | sparse_evidence | 10 | 0.000 | 0.000 | 0.900 | 0.000 | — |
| gallery-VR | recency_evidence | 10 | 0.100 | 0.100 | 0.800 | 0.100 | — |
| gallery-VS | no_memory | 18 | 0.000 | 0.000 | 0.000 | 0.500 | — |
| gallery-VS | sparse_evidence | 18 | 0.000 | 0.000 | 0.722 | 0.167 | — |
| gallery-VS | recency_evidence | 18 | 0.000 | 0.000 | 0.389 | 0.389 | — |
