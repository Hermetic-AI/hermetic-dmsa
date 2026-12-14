# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval-qwen3-4b | sparse_evidence | 120 | 1.000 | 0.000 | 0.283 | 0.283 | 0.235 | 3.600 |
| qwen3-8b | sparse_evidence | 120 | 0.450 | 0.550 | 0.481 | 0.217 | 0.245 | 3.370 |

## Runs

- `eval-qwen3-4b`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=431.7s
- `qwen3-8b`: model=qwen3:8b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=404.7s
