# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-32b-user-only-stop-newline | hybrid_evidence | 500 | 1.000 | 0.000 | 0.300 | 0.300 | 0.372 | 8.180 |

## Runs

- `qwen-hybrid-32b-user-only-stop-newline`: model=qwen3:32b protocol=ollama extraction=first_line max_tokens=128 records=500 errors=0 wall=4092.1s
