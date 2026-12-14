# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-8b-user-only-stop-newline | hybrid_evidence | 500 | 1.000 | 0.000 | 0.244 | 0.244 | 0.353 | 0.870 |

## Runs

- `qwen-hybrid-8b-user-only-stop-newline`: model=qwen3:8b protocol=ollama extraction=first_line max_tokens=128 records=500 errors=0 wall=435.5s
