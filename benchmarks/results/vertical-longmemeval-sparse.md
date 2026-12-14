# Vertical memory evaluation — LongMemEval retrieval layer

> 检索层代理指标：无模型、无回答生成，`official_score` 为 null，不是任何官方成绩。

Dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`
Commit: `4ce92a4abd7b1f56013ec8541fe2b9512c12a516` · Records: 500

## Overall

| Arm | Tasks | R_any@1 | R_any@5 | R_any@10 | R_any@20 | MRR | mean search ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| sparse | 500 | 0.282 | 0.748 | 0.912 | 0.936 | 0.486 | 149.21 |
| sparse_as_of | 500 | 0.268 | 0.718 | 0.874 | 0.896 | 0.464 | 143.23 |
| recency | 500 | 0.038 | 0.254 | 0.450 | 0.718 | 0.148 | 0.07 |

## By question type

| Type | Arm | Tasks | R_any@10 | MRR |
|---|---|---:|---:|---:|
| knowledge-update | sparse | 78 | 1.000 | 0.603 |
| knowledge-update | sparse_as_of | 78 | 1.000 | 0.610 |
| knowledge-update | recency | 78 | 0.513 | 0.179 |
| multi-session | sparse | 133 | 0.932 | 0.465 |
| multi-session | sparse_as_of | 133 | 0.932 | 0.465 |
| multi-session | recency | 133 | 0.489 | 0.155 |
| single-session-assistant | sparse | 56 | 0.911 | 0.439 |
| single-session-assistant | sparse_as_of | 56 | 0.911 | 0.439 |
| single-session-assistant | recency | 56 | 0.268 | 0.086 |
| single-session-preference | sparse | 30 | 0.600 | 0.215 |
| single-session-preference | sparse_as_of | 30 | 0.600 | 0.215 |
| single-session-preference | recency | 30 | 0.300 | 0.148 |
| single-session-user | sparse | 70 | 0.914 | 0.444 |
| single-session-user | sparse_as_of | 70 | 0.914 | 0.444 |
| single-session-user | recency | 70 | 0.286 | 0.108 |
| temporal-reasoning | sparse | 133 | 0.910 | 0.542 |
| temporal-reasoning | sparse_as_of | 133 | 0.767 | 0.454 |
| temporal-reasoning | recency | 133 | 0.571 | 0.170 |
