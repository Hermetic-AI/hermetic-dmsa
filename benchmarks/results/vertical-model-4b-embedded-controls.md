# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval-4b-default-embedded | sparse_evidence | 120 | 0.233 | 0.767 | 0.464 | 0.108 | 0.098 | 2.120 |
| eval-4b-forced-embedded | sparse_evidence | 120 | 1.000 | 0.000 | 0.233 | 0.233 | 0.234 | 2.110 |

## Runs

- `eval-4b-default-embedded`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=254.7s
- `eval-4b-forced-embedded`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=253.3s
