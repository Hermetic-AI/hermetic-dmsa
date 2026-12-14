# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-4b-embedded-forced | hybrid_evidence | 120 | 1.000 | 0.000 | 0.350 | 0.350 | 0.322 | 2.010 |

## Runs

- `qwen-hybrid-4b-embedded-forced`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=241.3s
