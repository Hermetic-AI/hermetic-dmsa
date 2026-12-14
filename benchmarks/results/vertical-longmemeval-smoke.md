# Vertical memory evaluation — LongMemEval retrieval layer

> 检索层代理指标：无模型、无回答生成，`official_score` 为 null，不是任何官方成绩。

Dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`
Commit: `4ce92a4abd7b1f56013ec8541fe2b9512c12a516` · Records: 3

## Overall

| Arm | Tasks | R_any@1 | R_any@5 | R_any@10 | R_any@20 | MRR | mean search ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| sparse | 3 | 0.667 | 0.667 | 1.000 | 1.000 | 0.722 | 140.15 |
| sparse_as_of | 3 | 0.667 | 0.667 | 1.000 | 1.000 | 0.722 | 141.80 |
| recency | 3 | 0.000 | 0.333 | 0.667 | 0.667 | 0.208 | 0.07 |

## By question type

| Type | Arm | Tasks | R_any@10 | MRR |
|---|---|---:|---:|---:|
| single-session-user | sparse | 3 | 1.000 | 0.722 |
| single-session-user | sparse_as_of | 3 | 1.000 | 0.722 |
| single-session-user | recency | 3 | 0.667 | 0.208 |
