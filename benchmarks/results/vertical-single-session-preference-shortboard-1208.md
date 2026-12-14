# single-session-preference 短板与默认检索配置（单独报告）

> 本地代理指标：无官方成绩，official_score 为 null；数字全部来自既有落盘产物，未重跑模型。

## 默认检索配置：hybrid

检索 R@5：sparse=0.706 → hybrid=0.942（Δ=23.6pp）。
端到端问答：sparse_evidence=0.216 → hybrid_evidence=0.286（Δ=7.0pp）。
配对 McNemar p=0.000187，counts={'paired_cases': 500, 'both_success': 83, 'base_only_success': 25, 'arm_only_success': 60, 'both_fail': 332}。

## 分题型 R@5 与 e2e

| Type | R@5 sparse | R@5 hybrid | Δpp | e2e sparse | e2e hybrid | Δpp | paired p |
|---|---:|---:|---:|---:|---:|---:|---:|
| knowledge-update | 0.8333 | 0.9872 | 15.4 | 0.3718 | 0.3718 | 0.0 | 1.0 |
| multi-session | 0.7143 | 0.9624 | 24.8 | 0.1203 | 0.1429 | 2.3 | 0.607239 |
| single-session-assistant | 0.6964 | 0.9643 | 26.8 | 0.3214 | 0.4286 | 10.7 | 0.109375 |
| single-session-preference | 0.3 | 0.6667 | 36.7 | 0.0 | 0.0 | 0.0 | None |
| single-session-user | 0.6286 | 0.9857 | 35.7 | 0.3714 | 0.6857 | 31.4 | 3e-06 |
| temporal-reasoning | 0.7594 | 0.9248 | 16.5 | 0.1429 | 0.1729 | 3.0 | 0.289062 |

## 短板：single-session-preference

status=present。
R@5：0.3 → 0.6667，距最佳题型差 32.0pp。
e2e：0.0 → 0.0，距最佳题型差 68.6pp；配对 McNemar p=None。

single-session-preference 为偏好题：substring e2e 恒为 0，该题型以 preference 指标计分，不以 e2e 判断。
prefer_hit_rate：sparse_evidence=0.1333 → hybrid_evidence=0.3（n=30）；prefer_hit_rate_scorable_only=0.1333 → 0.5625；avoid_violation_rate=0.0 → 0.0。
