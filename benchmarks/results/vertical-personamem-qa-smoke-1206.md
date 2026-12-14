# Vertical memory evaluation — personamem end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 20 · Errors: 0 · Judge: False · CJK scoring: False
Dataset: `F:\ds\hf\bowen-upenn__PersonaMem-v1\questions_32k.csv`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 20 | 1.000 | 0.100 | 0.100 | 0.133 | — | — | 0.350 | 4.430 |
| sparse_evidence | 20 | 1.000 | 0.000 | 0.000 | 0.031 | — | — | 0.550 | 6.130 |
| recency_evidence | 20 | 1.000 | 0.050 | 0.050 | 0.071 | — | — | 0.450 | 4.840 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| provide_preference_aligned_recommendations | no_memory | 4 | 0.000 | 0.000 | — | — | 0.500 |
| provide_preference_aligned_recommendations | sparse_evidence | 4 | 0.000 | 0.000 | — | — | 0.500 |
| provide_preference_aligned_recommendations | recency_evidence | 4 | 0.000 | 0.000 | — | — | 0.500 |
| recall_user_shared_facts | no_memory | 4 | 0.000 | 0.000 | — | — | 0.000 |
| recall_user_shared_facts | sparse_evidence | 4 | 0.000 | 0.000 | — | — | 0.500 |
| recall_user_shared_facts | recency_evidence | 4 | 0.000 | 0.000 | — | — | 0.000 |
| recalling_the_reasons_behind_previous_updates | no_memory | 3 | 0.000 | 0.000 | — | — | 0.333 |
| recalling_the_reasons_behind_previous_updates | sparse_evidence | 3 | 0.000 | 0.000 | — | — | 0.333 |
| recalling_the_reasons_behind_previous_updates | recency_evidence | 3 | 0.000 | 0.000 | — | — | 0.333 |
| suggest_new_ideas | no_memory | 6 | 0.333 | 0.333 | — | — | 0.333 |
| suggest_new_ideas | sparse_evidence | 6 | 0.000 | 0.000 | — | — | 0.500 |
| suggest_new_ideas | recency_evidence | 6 | 0.167 | 0.167 | — | — | 0.500 |
| track_full_preference_evolution | no_memory | 3 | 0.000 | 0.000 | — | — | 0.667 |
| track_full_preference_evolution | sparse_evidence | 3 | 0.000 | 0.000 | — | — | 1.000 |
| track_full_preference_evolution | recency_evidence | 3 | 0.000 | 0.000 | — | — | 1.000 |
