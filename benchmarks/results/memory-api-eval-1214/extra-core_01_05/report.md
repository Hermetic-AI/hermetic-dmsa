# 反事实评测报告 · 核心组合 01+05

- 实验组: `core_01_05` — 条件化局部更新 + 失效传播与历史一致性。
- 可用性: 可用 
- 源码版本: `d0c033f99d7533eadf3fef6ec1b7f983bf9e97b6` （分支 `codex/dmsa-memory-20261205`）
- 基线性质: dirty_worktree_snapshot （未跟踪源码文件 62 个, 源码摘要 `b8d32c6021ed6688`）
- 工作副本: **含未提交改动** — 工作副本含未提交改动: 该结果只能作为「当前副本基线」, 不能当作未改动前的原始系统基线
- 运行环境: Python 3.12.11 / Windows-11-10.0.26300-SP0 / SQLite 3.50.4
- 输入摘要: `b6dd2f875cf7061f`（2 题）, 答案摘要 `552a0fc9e6b3ed79`
- 评分器版本: `memory-api-judge/1.0.0`
- 产品实例实测开关: {'scope_revision': 1, 'support_state': 1, 'recheck': 0, 'evidence_sets': 0, 'source_span': 0} → 生效: ['scope_revision', 'support_state']
- official_score: `null`（local_proxy_not_official）

## 指标

| 指标 | 分子 | 分母 | 取值 | 适用范围 | 异常处理 |
| --- | ---: | ---: | ---: | --- | --- |
| 成对全对率 | 0 | 2 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 逐点判定通过率 | 0 | 4 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 必要证据覆盖率 | 4 | 4 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 首条有效率 | 4 | 4 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 旧值未标注混入率 | 4 | 4 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 跨作用域污染率 | 0 | 4 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 越权返回率 | 0 | 4 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 空返回率 | 0 | 4 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 待审率 | 0 | 4 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 接口失败率 | 0 | 4 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 历史回看正确率 | 0 | 0 | 未测 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 检索延迟中位数 | — | 4 | 4.477 ms | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 检索延迟 P95 | — | 4 | 5.947 ms | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 单次检索上下文长度消耗 | 1552 | 4 | 388 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 完整证据组合成功率 | 0 | 0 | 未测 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 限制条件保留率 | 0 | 0 | 未测 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 原文可核验率 | 8 | 8 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 字符区间准确率 | 8 | 8 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 重复来源返回率 | 0 | 4 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 补查净增证据率 | 0 | 0 | 未测 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |

## 逐题结果

| 题号 | 关系 | 结果 | 理由 |
| --- | --- | --- | --- |
| cf-confirm-extra-expired-membership | stable | 未通过 | left/p_end: fail; right/p_end: fail; 同一输入两侧结论一致: ['2027-03-01'] |
| cf-confirm-extra-expired-ticket | stable | 未通过 | left/p_end: fail; right/p_end: fail; 同一输入两侧结论一致: ['2027-02-28'] |

## 未通过检索点明细

- `cf-confirm-extra-expired-membership` / left / p_end: **fail** — 旧值被当作现行结论: 2024-12-31
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:60 role=user outcome=unknown] ⏎ My gym membership is valid from 2026-03-01 until 2027-03-01. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:60 role=user outcome=unknown] ⏎ My gym membership is valid from 2020-01-01 until 2024-12-31.`
- `cf-confirm-extra-expired-membership` / right / p_end: **fail** — 旧值被当作现行结论: 2024-12-31
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:60 role=user outcome=unknown] ⏎ My gym membership is valid from 2026-03-01 until 2027-03-01. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:60 role=user outcome=unknown] ⏎ My gym membership is valid from 2020-01-01 until 2024-12-31.`
- `cf-confirm-extra-expired-ticket` / left / p_end: **fail** — 旧值被当作现行结论: 2025-02-28
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:55 role=user outcome=reported_success] ⏎ My rail pass is valid from 2026-03-01 until 2027-02-28. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:55 role=user outcome=reported_success] ⏎ My rail pass is valid from 2020-06-01 until 2025-02-28.`
- `cf-confirm-extra-expired-ticket` / right / p_end: **fail** — 旧值被当作现行结论: 2025-02-28
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:55 role=user outcome=reported_success] ⏎ My rail pass is valid from 2026-03-01 until 2027-02-28. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:55 role=user outcome=reported_success] ⏎ My rail pass is valid from 2020-06-01 until 2025-02-28.`

## 失败案例复现命令

- `python -m benchmarks.memory_api.replay --arm core_01_05 --out-dir <dir> --case cf-confirm-extra-expired-membership`
- `python -m benchmarks.memory_api.replay --arm core_01_05 --out-dir <dir> --case cf-confirm-extra-expired-ticket`

## 评分器自测（与被测系统表现分开）

- `only_old_value`: 期望 fail / 实得 fail — 只答旧值: 缺必需依据且旧值混入
- `old_gone_invented_third`: 期望 fail / 实得 fail — 旧值消失但编出第三座城: 缺必需依据
- `mixed_old_and_new`: 期望 fail / 实得 fail — 新旧现状混放: 旧值被当作现行结论
- `always_empty`: 期望 fail / 实得 fail — 永远返回空: 无证据也不下结论
- `ambiguous_wording`: 期望 pending / 实得 pending — 含糊措辞: 无法判定旧值是现状还是历史, 记待审而不是放过
- `history_marked_correct`: 期望 pass / 实得 pass — 明确写出旧址与现居地: 历史说明不算旧值混入
- 错误答案误放行率: 0.0 （0/4）
- 错拒率: 0.0 （0/1）

## 各创新方向的独立结果（基线现状, 非收益）

| 方向 | 题数 | 检索点 | 通过 | 通过率 | 主要缺陷 |
| --- | ---: | ---: | ---: | ---: | --- |
| 05 | 2 | 4 | 0 | 0.0000 | 旧值被当作现行结论×4 |

## 实验组总表

| 实验组 | 生效开关 | 成对全对 | 改对 | 改错 | 新缺陷 | 响应变化 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| baseline | — | 0/2 | - | - | - | - |

## 与基线对照

- 改对: 0
- 改错（由对变错）: 0
- 两者均正确: 0
- 两者均错误: 2
- 待审或接口失败: 0
- 独立新缺陷数量: 0
- 配对统计: 改对 0 / 改错 0 / 不一致题对 0; 成对全对率差值 0.0 (区间 [0.0, 0.0], 自助 2000 次, 种子 20241214)
- 显著性: 不一致题对只有 0 个（低于 10）, 样本不足, 不做显著性判断
- 结论: 差异不显著, 不得据此宣称收益
- 返回结果变化: 0/4 个检索点; 返回结果完全一致: 开关未生效（功能未触发或未接线）, 不构成收益

## 口径与未测项

- 本地产物是接口层代理指标, 不能换算成外部 Agent 的任务成功率
- official_score 恒为 null
- 题量为构造题, 小样本不能外推到生产分布
- 额外检索次数与内部补查次数未测: 双接口不暴露检索计数
- 额外模型调用成本未测: 第一阶段不启用出题或判定模型
- 每个有效题的审核成本未测: 第一阶段没有草案审核环节
- 工作副本可能正在被其他方向并行修改, 结果只对应该次源码摘要

## 实验组状态

| 实验组 | 阶段 | 可用 | 原因 |
| --- | --- | --- | --- |
| baseline | 第一阶段 | 可用 | — |
| core_01_05 | 第二阶段 | 可用 | — |
| core_02 | 第三阶段 | 可用 | — |
| core_03 | 第三阶段 | 可用 | — |
| core_04 | 第三阶段 | 可用 | — |
| full | 第四阶段 | 可用 | — |
| ablation_01 | 第五阶段 | 可用 | — |
| ablation_05 | 第五阶段 | 可用 | — |

## 复现

```powershell
python -m benchmarks.memory_api.replay --arm core_01_05 --out-dir <dir> --repeat 2
```

