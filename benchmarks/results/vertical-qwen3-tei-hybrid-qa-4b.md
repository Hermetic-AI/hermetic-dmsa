# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval-qwen3-4b-qwen-tei-evidence | hybrid_evidence | 500 | 1.000 | 0.000 | 0.286 | 0.286 | 0.277 | 1.960 |

## Runs

- `eval-qwen3-4b-qwen-tei-evidence`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=500 errors=0 wall=980.3s
