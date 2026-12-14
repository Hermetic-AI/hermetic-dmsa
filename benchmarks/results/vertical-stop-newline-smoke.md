# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| stop-newline-smoke-4b | hybrid_evidence | 3 | 1.000 | 0.000 | 0.667 | 0.667 | 0.667 | 1.400 |
| stop-newline-smoke-32b | hybrid_evidence | 3 | 1.000 | 0.000 | 0.667 | 0.667 | 0.667 | 15.910 |

## Runs

- `stop-newline-smoke-4b`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=3 errors=0 wall=4.2s
- `stop-newline-smoke-32b`: model=qwen3:32b protocol=ollama extraction=first_line max_tokens=128 records=3 errors=0 wall=47.7s
