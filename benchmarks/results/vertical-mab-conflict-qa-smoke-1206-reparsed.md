# Vertical memory evaluation — mab end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 20 · Errors: 0 · Judge: True · CJK scoring: False
Dataset: `F:\ds\hf\ai-hyz__MemoryAgentBench\data\Conflict_Resolution-00000-of-00001.parquet`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 20 | 1.000 | 0.000 | 0.000 | 0.014 | — | 0.050 | — | 5.010 |
| sparse_evidence | 20 | 1.000 | 0.100 | 0.100 | 0.100 | — | 0.300 | — | 6.470 |
| recency_evidence | 20 | 1.000 | 0.000 | 0.000 | 0.000 | — | 0.350 | — | 6.030 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| Conflict_Resolution | no_memory | 20 | 0.000 | 0.000 | — | 0.050 | — |
| Conflict_Resolution | sparse_evidence | 20 | 0.100 | 0.100 | — | 0.300 | — |
| Conflict_Resolution | recency_evidence | 20 | 0.000 | 0.000 | — | 0.350 | — |
