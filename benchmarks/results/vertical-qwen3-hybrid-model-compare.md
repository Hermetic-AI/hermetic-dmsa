# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-4b-forced | hybrid_evidence | 120 | 1.000 | 0.000 | 0.333 | 0.333 | 0.331 | 1.960 |
| qwen-hybrid-8b-forced | hybrid_evidence | 120 | 1.000 | 0.000 | 0.308 | 0.308 | 0.397 | 1.140 |
| qwen-hybrid-14b-forced | hybrid_evidence | 120 | 1.000 | 0.000 | 0.308 | 0.308 | 0.356 | 4.050 |

## Runs

- `qwen-hybrid-4b-forced`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=235.0s
- `qwen-hybrid-8b-forced`: model=qwen3:8b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=136.6s
- `qwen-hybrid-14b-forced`: model=qwen3:14b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=485.6s
