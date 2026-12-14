# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| eval-4b | sparse_evidence | 2 | 1.000 | 0.000 | 0.500 | 0.500 | 0.182 | 4.310 |
| eval-4b | sparse_evidence_dated | 2 | 1.000 | 0.000 | 0.500 | 0.500 | 0.500 | 6.030 |
| eval-4b | sparse_evidence_gated | 2 | 1.000 | 0.000 | 0.500 | 0.500 | 0.500 | 7.260 |
| stock-4b | sparse_evidence | 2 | 1.000 | 0.000 | 0.000 | 0.000 | 0.000 | 16.180 |
| stock-4b | sparse_evidence_dated | 2 | 1.000 | 0.000 | 0.000 | 0.000 | 0.000 | 21.590 |
| stock-4b | sparse_evidence_gated | 2 | 1.000 | 0.000 | 0.000 | 0.000 | 0.000 | 23.450 |

## Runs

- `eval-4b`: model=dmsa-eval-qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=2 errors=0 wall=35.2s
- `stock-4b`: model=qwen3:4b protocol=ollama extraction=first_line max_tokens=128 records=2 errors=0 wall=122.4s
