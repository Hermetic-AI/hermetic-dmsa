# Vertical memory evaluation — LongMemEval retrieval layer

> 检索层代理指标：无模型、无回答生成，`official_score` 为 null，不是任何官方成绩。

Dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`
Commit: `b8f658cd7510f79f2b1da8987e4ddf53939ecc54` · Records: 500

## Overall

| Arm | Tasks | R_any@1 | R_any@5 | MRR | mean search ms |
|---|---:|---:|---:|---:|---:|
| sparse | 500 | 0.282 | 0.706 | 0.452 | 157.08 |

## By question type

| Type | Arm | Tasks | R_any@5 | MRR |
|---|---|---:|---:|---:|
| knowledge-update | sparse | 78 | 0.833 | 0.577 |
| multi-session | sparse | 133 | 0.714 | 0.429 |
| single-session-assistant | sparse | 56 | 0.696 | 0.405 |
| single-session-preference | sparse | 30 | 0.300 | 0.159 |
| single-session-user | sparse | 70 | 0.629 | 0.397 |
| temporal-reasoning | sparse | 133 | 0.759 | 0.517 |
