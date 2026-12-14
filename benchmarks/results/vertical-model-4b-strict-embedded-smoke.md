# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval-4b-strict-embedded-smoke | sparse_evidence | 6 | 0.500 | 0.500 | 0.667 | 0.333 | 0.333 | 1.950 |

## Runs

- `eval-4b-strict-embedded-smoke`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=6 errors=0 wall=11.7s
