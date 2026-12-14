# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen-hybrid-4b-user-only-stop-newline | hybrid_evidence | 500 | 1.000 | 0.000 | 0.270 | 0.270 | 0.269 | 0.820 |

## Runs

- `qwen-hybrid-4b-user-only-stop-newline`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=500 errors=0 wall=408.1s
