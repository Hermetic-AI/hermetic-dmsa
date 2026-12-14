# Vertical memory evaluation — beam end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 20 · Errors: 0 · Judge: True · CJK scoring: False
Dataset: `F:\ds\hf\Mohammadta__BEAM\data\100K-00000-of-00001.parquet`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 20 | 1.000 | 0.000 | 0.000 | 0.176 | 0.000 | 0.643 | — | 2.980 |
| sparse_evidence | 20 | 1.000 | 0.000 | 0.000 | 0.143 | 0.944 | 0.667 | — | 3.750 |
| recency_evidence | 20 | 1.000 | 0.000 | 0.000 | 0.127 | 1.000 | 0.429 | — | 3.390 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| beam-abstention | no_memory | 2 | 0.000 | 0.000 | — | 1.000 | — |
| beam-abstention | sparse_evidence | 2 | 0.000 | 0.000 | — | 1.000 | — |
| beam-abstention | recency_evidence | 2 | 0.000 | 0.000 | — | 1.000 | — |
| beam-contradiction_resolution | no_memory | 2 | 0.000 | 0.000 | 0.000 | 0.000 | — |
| beam-contradiction_resolution | sparse_evidence | 2 | 0.000 | 0.000 | 1.000 | 0.500 | — |
| beam-contradiction_resolution | recency_evidence | 2 | 0.000 | 0.000 | 1.000 | 0.000 | — |
| beam-event_ordering | no_memory | 2 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| beam-event_ordering | sparse_evidence | 2 | 0.000 | 0.000 | 1.000 | 1.000 | — |
| beam-event_ordering | recency_evidence | 2 | 0.000 | 0.000 | 1.000 | 0.000 | — |
| beam-information_extraction | no_memory | 2 | 0.000 | 0.000 | 0.000 | 0.000 | — |
| beam-information_extraction | sparse_evidence | 2 | 0.000 | 0.000 | 1.000 | 0.000 | — |
| beam-information_extraction | recency_evidence | 2 | 0.000 | 0.000 | 1.000 | 0.500 | — |
| beam-instruction_following | no_memory | 2 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| beam-instruction_following | sparse_evidence | 2 | 0.000 | 0.000 | 1.000 | 1.000 | — |
| beam-instruction_following | recency_evidence | 2 | 0.000 | 0.000 | 1.000 | 1.000 | — |
| beam-knowledge_update | no_memory | 2 | 0.000 | 0.000 | 0.000 | 1.000 | — |
| beam-knowledge_update | sparse_evidence | 2 | 0.000 | 0.000 | 1.000 | 1.000 | — |
| beam-knowledge_update | recency_evidence | 2 | 0.000 | 0.000 | 1.000 | 1.000 | — |
| beam-multi_session_reasoning | no_memory | 2 | 0.000 | 0.000 | 0.000 | 0.500 | — |
| beam-multi_session_reasoning | sparse_evidence | 2 | 0.000 | 0.000 | 1.000 | 0.500 | — |
| beam-multi_session_reasoning | recency_evidence | 2 | 0.000 | 0.000 | 1.000 | 0.000 | — |
| beam-preference_following | no_memory | 2 | 0.000 | 0.000 | 0.000 | — | — |
| beam-preference_following | sparse_evidence | 2 | 0.000 | 0.000 | 1.000 | — | — |
| beam-preference_following | recency_evidence | 2 | 0.000 | 0.000 | 1.000 | — | — |
| beam-summarization | no_memory | 2 | 0.000 | 0.000 | 0.000 | — | — |
| beam-summarization | sparse_evidence | 2 | 0.000 | 0.000 | 1.000 | — | — |
| beam-summarization | recency_evidence | 2 | 0.000 | 0.000 | 1.000 | — | — |
| beam-temporal_reasoning | no_memory | 2 | 0.000 | 0.000 | 0.000 | 0.500 | — |
| beam-temporal_reasoning | sparse_evidence | 2 | 0.000 | 0.000 | 0.500 | 0.500 | — |
| beam-temporal_reasoning | recency_evidence | 2 | 0.000 | 0.000 | 1.000 | 0.500 | — |
