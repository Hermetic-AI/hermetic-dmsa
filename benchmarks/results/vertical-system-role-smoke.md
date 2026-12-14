# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-4b-user-only-smoke | hybrid_evidence | 2 | 1.000 | 0.000 | 1.000 | 1.000 | 1.000 | 2.870 |

## Runs

- `qwen-hybrid-4b-user-only-smoke`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=2 errors=0 wall=5.7s
