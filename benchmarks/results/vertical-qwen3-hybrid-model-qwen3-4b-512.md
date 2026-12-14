# Model comparison on frozen evidence

> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。

| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| qwen3-4b-chat-role-512 | hybrid_evidence | 120 | 1.000 | 0.000 | 0.033 | 0.033 | 0.078 | 5.770 |

## Runs

- `qwen3-4b-chat-role-512`: model=qwen3:4b protocol=ollama extraction=first_line max_tokens=512 records=120 errors=0 wall=692.5s
