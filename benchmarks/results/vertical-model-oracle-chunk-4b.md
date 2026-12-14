# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen3-4b-oracle-gold-chunk | oracle_gold_chunk_NOT_DEPLOYABLE | 120 | 1.000 | 0.000 | 0.358 | 0.358 | 0.292 | 1.850 |

## Runs

- `qwen3-4b-oracle-gold-chunk`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=221.7s
