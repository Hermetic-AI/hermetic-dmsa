# Vertical memory evaluation — personamem end-to-end QA

> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。

Model: `dmsa-eval-qwen3:4b` · Records: 100 · Errors: 0 · Judge: False · CJK scoring: False
Dataset: `F:\ds\hf\bowen-upenn__PersonaMem-v1\questions_32k.csv`

## Overall

| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | judge acc (unverified) | mcq acc | mean s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no_memory | 100 | 1.000 | 0.010 | 0.010 | 0.066 | — | — | 0.390 | 1.640 |
| sparse_evidence | 100 | 1.000 | 0.010 | 0.010 | 0.041 | — | — | 0.490 | 2.240 |
| recency_evidence | 100 | 1.000 | 0.000 | 0.000 | 0.034 | — | — | 0.400 | 2.240 |

## By question type

| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |
|---|---|---:|---:|---:|---:|---:|---:|
| generalizing_to_new_scenarios | no_memory | 10 | 0.100 | 0.100 | — | — | 0.200 |
| generalizing_to_new_scenarios | sparse_evidence | 10 | 0.000 | 0.000 | — | — | 0.600 |
| generalizing_to_new_scenarios | recency_evidence | 10 | 0.000 | 0.000 | — | — | 0.400 |
| provide_preference_aligned_recommendations | no_memory | 9 | 0.000 | 0.000 | — | — | 0.111 |
| provide_preference_aligned_recommendations | sparse_evidence | 9 | 0.000 | 0.000 | — | — | 0.333 |
| provide_preference_aligned_recommendations | recency_evidence | 9 | 0.000 | 0.000 | — | — | 0.333 |
| recall_user_shared_facts | no_memory | 22 | 0.000 | 0.000 | — | — | 0.455 |
| recall_user_shared_facts | sparse_evidence | 22 | 0.000 | 0.000 | — | — | 0.545 |
| recall_user_shared_facts | recency_evidence | 22 | 0.000 | 0.000 | — | — | 0.364 |
| recalling_facts_mentioned_by_the_user | no_memory | 3 | 0.000 | 0.000 | — | — | 0.333 |
| recalling_facts_mentioned_by_the_user | sparse_evidence | 3 | 0.000 | 0.000 | — | — | 0.333 |
| recalling_facts_mentioned_by_the_user | recency_evidence | 3 | 0.000 | 0.000 | — | — | 0.333 |
| recalling_the_reasons_behind_previous_updates | no_memory | 17 | 0.000 | 0.000 | — | — | 0.765 |
| recalling_the_reasons_behind_previous_updates | sparse_evidence | 17 | 0.000 | 0.000 | — | — | 0.882 |
| recalling_the_reasons_behind_previous_updates | recency_evidence | 17 | 0.000 | 0.000 | — | — | 0.941 |
| suggest_new_ideas | no_memory | 16 | 0.000 | 0.000 | — | — | 0.000 |
| suggest_new_ideas | sparse_evidence | 16 | 0.062 | 0.062 | — | — | 0.188 |
| suggest_new_ideas | recency_evidence | 16 | 0.000 | 0.000 | — | — | 0.000 |
| track_full_preference_evolution | no_memory | 23 | 0.000 | 0.000 | — | — | 0.522 |
| track_full_preference_evolution | sparse_evidence | 23 | 0.000 | 0.000 | — | — | 0.391 |
| track_full_preference_evolution | recency_evidence | 23 | 0.000 | 0.000 | — | — | 0.348 |
