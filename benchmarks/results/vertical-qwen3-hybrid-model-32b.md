# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-32b-forced | hybrid_evidence | 120 | 1.000 | 0.000 | 0.392 | 0.392 | 0.397 | 14.310 |

## Runs

- `qwen-hybrid-32b-forced`: model=qwen3:32b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=1716.8s
