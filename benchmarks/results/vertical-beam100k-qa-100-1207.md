# Vertical memory evaluation — beam end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 100 · Errors: 0 · Judge: True · CJK scoring: False
Dataset: `F:\ds\hf\Mohammadta__BEAM\data\100K-00000-of-00001.parquet`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 100 | 1.000 | 0.000 | 0.000 | 0.193 | 0.000 | 0.297 | — | 1.440 |
| sparse_evidence | 100 | 1.000 | 0.010 | 0.010 | 0.165 | 0.862 | 0.455 | — | 2.170 |
| recency_evidence | 100 | 1.000 | 0.000 | 0.000 | 0.182 | 1.000 | 0.452 | — | 2.030 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| beam-abstention | no_memory | 10 | 0.000 | 0.000 | — | 0.250 | — |
| beam-abstention | sparse_evidence | 10 | 0.000 | 0.000 | — | 0.286 | — |
| beam-abstention | recency_evidence | 10 | 0.000 | 0.000 | — | 0.500 | — |
| beam-contradiction_resolution | no_memory | 10 | 0.000 | 0.000 | 0.000 | 0.111 | — |
| beam-contradiction_resolution | sparse_evidence | 10 | 0.000 | 0.000 | 1.000 | 0.600 | — |
| beam-contradiction_resolution | recency_evidence | 10 | 0.000 | 0.000 | 1.000 | 0.444 | — |
| beam-event_ordering | no_memory | 10 | 0.000 | 0.000 | 0.000 | 0.200 | — |
| beam-event_ordering | sparse_evidence | 10 | 0.000 | 0.000 | 0.900 | 0.400 | — |
| beam-event_ordering | recency_evidence | 10 | 0.000 | 0.000 | 1.000 | 0.143 | — |
| beam-information_extraction | no_memory | 10 | 0.000 | 0.000 | 0.000 | 0.000 | — |
| beam-information_extraction | sparse_evidence | 10 | 0.000 | 0.000 | 0.600 | 0.286 | — |
| beam-information_extraction | recency_evidence | 10 | 0.000 | 0.000 | 1.000 | 0.500 | — |
| beam-instruction_following | no_memory | 10 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| beam-instruction_following | sparse_evidence | 10 | 0.000 | 0.000 | 0.800 | 1.000 | — |
| beam-instruction_following | recency_evidence | 10 | 0.000 | 0.000 | 1.000 | 1.000 | — |
| beam-knowledge_update | no_memory | 10 | 0.000 | 0.000 | 0.000 | 0.111 | — |
| beam-knowledge_update | sparse_evidence | 10 | 0.100 | 0.100 | 1.000 | 0.300 | — |
| beam-knowledge_update | recency_evidence | 10 | 0.000 | 0.000 | 1.000 | 0.200 | — |
| beam-multi_session_reasoning | no_memory | 10 | 0.000 | 0.000 | 0.000 | 0.400 | — |
| beam-multi_session_reasoning | sparse_evidence | 10 | 0.000 | 0.000 | 0.800 | 0.800 | — |
| beam-multi_session_reasoning | recency_evidence | 10 | 0.000 | 0.000 | 1.000 | 0.800 | — |
| beam-preference_following | no_memory | 10 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| beam-preference_following | sparse_evidence | 10 | 0.000 | 0.000 | 0.800 | 1.000 | — |
| beam-preference_following | recency_evidence | 10 | 0.000 | 0.000 | 1.000 | 1.000 | — |
| beam-summarization | no_memory | 10 | 0.000 | 0.000 | 0.000 | — | — |
| beam-summarization | sparse_evidence | 10 | 0.000 | 0.000 | 1.000 | — | — |
| beam-summarization | recency_evidence | 10 | 0.000 | 0.000 | 1.000 | — | — |
| beam-temporal_reasoning | no_memory | 10 | 0.000 | 0.000 | 0.000 | 0.286 | — |
| beam-temporal_reasoning | sparse_evidence | 10 | 0.000 | 0.000 | 0.900 | 0.111 | — |
| beam-temporal_reasoning | recency_evidence | 10 | 0.000 | 0.000 | 1.000 | 0.250 | — |
