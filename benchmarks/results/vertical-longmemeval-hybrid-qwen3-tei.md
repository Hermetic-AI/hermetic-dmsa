# Vertical memory evaluation — LongMemEval retrieval layer

> 检索层代理指标：无模型、无回答生成，`official_score` 为 null，不是任何官方成绩。

Dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`
Commit: `2330ab7ba005d913643ac66d0627159cabfcc795` · Records: 500

## Overall

| Arm | Tasks | R_any@1 | R_any@5 | MRR | mean search ms |
|---|---:|---:|---:|---:|---:|
| sparse | 500 | 0.282 | 0.706 | 0.452 | 152.57 |
| hybrid | 500 | 0.708 | 0.942 | 0.808 | 235.17 |

## By question type

| Type | Arm | Tasks | R_any@5 | MRR |
|---|---|---:|---:|---:|
| knowledge-update | sparse | 78 | 0.833 | 0.577 |
| knowledge-update | hybrid | 78 | 0.987 | 0.891 |
| multi-session | sparse | 133 | 0.714 | 0.429 |
| multi-session | hybrid | 133 | 0.962 | 0.823 |
| single-session-assistant | sparse | 56 | 0.696 | 0.405 |
| single-session-assistant | hybrid | 56 | 0.964 | 0.866 |
| single-session-preference | sparse | 30 | 0.300 | 0.159 |
| single-session-preference | hybrid | 30 | 0.667 | 0.384 |
| single-session-user | sparse | 70 | 0.629 | 0.397 |
| single-session-user | hybrid | 70 | 0.986 | 0.827 |
| temporal-reasoning | sparse | 133 | 0.759 | 0.517 |
| temporal-reasoning | hybrid | 133 | 0.925 | 0.805 |
