# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-4b-forced-512 | hybrid_evidence | 120 | 1.000 | 0.000 | 0.333 | 0.333 | 0.331 | 6.210 |

## Runs

- `qwen-hybrid-4b-forced-512`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=512 records=120 errors=0 wall=745.7s
