# Vertical memory evaluation — mab end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 100 · Errors: 0 · Judge: True · CJK scoring: False
Dataset: `F:\ds\hf\ai-hyz__MemoryAgentBench\data\Conflict_Resolution-00000-of-00001.parquet`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 100 | 1.000 | 0.110 | 0.110 | 0.089 | — | 0.180 | — | 1.430 |
| sparse_evidence | 100 | 1.000 | 0.170 | 0.170 | 0.159 | — | 0.360 | — | 2.350 |
| recency_evidence | 100 | 1.000 | 0.140 | 0.140 | 0.140 | — | 0.320 | — | 2.290 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| Conflict_Resolution | no_memory | 100 | 0.110 | 0.110 | — | 0.180 | — |
| Conflict_Resolution | sparse_evidence | 100 | 0.170 | 0.170 | — | 0.360 | — |
| Conflict_Resolution | recency_evidence | 100 | 0.140 | 0.140 | — | 0.320 | — |
