# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen3-4b-oracle-gold-session | oracle_gold_session_NOT_DEPLOYABLE | 120 | 1.000 | 0.000 | 0.183 | 0.183 | 0.194 | 1.670 |

## Runs

- `qwen3-4b-oracle-gold-session`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=120 errors=0 wall=200.9s
