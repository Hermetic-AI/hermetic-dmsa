# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen3-8b-prior | prior | 120 | 1.000 | 0.000 | 0.025 | 0.025 | 0.071 | 0.580 |

## Runs

- `qwen3-8b-prior`: model=qwen3:8b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=69.6s
