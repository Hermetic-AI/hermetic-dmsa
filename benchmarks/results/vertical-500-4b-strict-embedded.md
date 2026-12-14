# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval-4b-strict-embedded | sparse_evidence | 500 | 0.348 | 0.652 | 0.397 | 0.138 | 0.115 | 2.130 |

## Runs

- `eval-4b-strict-embedded`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=500 errors=0 wall=1065.3s
