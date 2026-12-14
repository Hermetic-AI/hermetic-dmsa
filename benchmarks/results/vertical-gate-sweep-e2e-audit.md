# End-to-end gate threshold sweep (counterfactual)

> 复用同一轮冻结回答：只有门决策随阈值变化；弃答记为未答对。`official_score` 为 null。

| Threshold | Tasks | answered_rate | abstain_rate | answer_accuracy | end_to_end_accuracy | mean_f1 | abstain_precision | abstain_recall | answer_rate_on_miss | wrong_answer_rate_on_miss | fabrication_rate_on_miss |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| gate@0 | 500 | 1.000 | 0.000 | 0.198 | 0.198 | 0.207 | — | 0.000 | 1.000 | 0.943 | 0.943 |
| gate@0.3 | 500 | 0.828 | 0.172 | 0.227 | 0.188 | 0.184 | 0.779 | 0.479 | 0.521 | 0.486 | 0.486 |
| gate@0.5 | 500 | 0.676 | 0.324 | 0.257 | 0.174 | 0.165 | 0.617 | 0.714 | 0.286 | 0.257 | 0.257 |
| gate@0.7 | 500 | 0.402 | 0.598 | 0.318 | 0.128 | 0.117 | 0.452 | 0.964 | 0.036 | 0.036 | 0.036 |
| gate@0.9 | 500 | 0.142 | 0.858 | 0.408 | 0.058 | 0.050 | 0.324 | 0.993 | 0.007 | 0.007 | 0.007 |
| gate@1 | 500 | 0.126 | 0.874 | 0.460 | 0.058 | 0.045 | 0.318 | 0.993 | 0.007 | 0.007 | 0.007 |
| oracle_gold_miss_NOT_DEPLOYABLE | 500 | 0.720 | 0.280 | 0.253 | 0.182 | 0.177 | 1.000 | 1.000 | 0.000 | 0.000 | 0.000 |
