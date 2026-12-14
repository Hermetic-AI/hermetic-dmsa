# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval-4b-strict-embedded | sparse_evidence | 120 | 0.450 | 0.550 | 0.407 | 0.183 | 0.156 | 2.130 |

## Runs

- `eval-4b-strict-embedded`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=256.1s
