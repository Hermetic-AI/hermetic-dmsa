# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval-qwen3-4b | hybrid_evidence | 500 | 1.000 | 0.000 | 0.280 | 0.280 | 0.254 | 2.180 |

## Runs

- `eval-qwen3-4b`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=500 errors=0 wall=1089.7s
