# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval-4b-forced | sparse_evidence | 120 | 1.000 | 0.000 | 0.283 | 0.283 | 0.235 | 2.730 |
| qwen3-8b-forced | sparse_evidence | 120 | 1.000 | 0.000 | 0.233 | 0.233 | 0.278 | 1.140 |

## Runs

- `eval-4b-forced`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=327.2s
- `qwen3-8b-forced`: model=qwen3:8b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=136.5s
