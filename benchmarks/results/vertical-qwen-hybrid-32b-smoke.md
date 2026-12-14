# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-32b-forced | hybrid_evidence | 1 | 1.000 | 0.000 | 1.000 | 1.000 | 0.400 | 92.550 |

## Runs

- `qwen-hybrid-32b-forced`: model=qwen3:32b protocol=ollama extraction=first_line max_tokens=128 records=1 errors=0 wall=92.6s
