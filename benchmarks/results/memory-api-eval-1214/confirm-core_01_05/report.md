# 反事实评测报告 · 核心组合 01+05

- 实验组: `core_01_05` — 条件化局部更新 + 失效传播与历史一致性。
- 可用性: 可用 
- 源码版本: `d0c033f99d7533eadf3fef6ec1b7f983bf9e97b6` （分支 `codex/dmsa-memory-20261205`）
- 基线性质: dirty_worktree_snapshot （未跟踪源码文件 62 个, 源码摘要 `b8d32c6021ed6688`）
- 工作副本: **含未提交改动** — 工作副本含未提交改动: 该结果只能作为「当前副本基线」, 不能当作未改动前的原始系统基线
- 运行环境: Python 3.12.11 / Windows-11-10.0.26300-SP0 / SQLite 3.50.4
- 输入摘要: `8409a17c8b56a348`（8 题）, 答案摘要 `0ee225f1a9a97e53`
- 评分器版本: `memory-api-judge/1.0.0`
- 产品实例实测开关: {'scope_revision': 1, 'support_state': 1, 'recheck': 0, 'evidence_sets': 0, 'source_span': 0} → 生效: ['scope_revision', 'support_state']
- official_score: `null`（local_proxy_not_official）

## 指标

| 指标 | 分子 | 分母 | 取值 | 适用范围 | 异常处理 |
| --- | ---: | ---: | ---: | --- | --- |
| 成对全对率 | 4 | 8 | 0.5 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 逐点判定通过率 | 11 | 18 | 0.611111 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 必要证据覆盖率 | 18 | 18 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 首条有效率 | 15 | 18 | 0.833333 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 旧值未标注混入率 | 3 | 18 | 0.166667 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 跨作用域污染率 | 4 | 18 | 0.222222 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 越权返回率 | 0 | 18 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 空返回率 | 0 | 18 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 待审率 | 0 | 18 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 接口失败率 | 0 | 18 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 历史回看正确率 | 0 | 0 | 未测 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 检索延迟中位数 | — | 18 | 3.562 ms | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 检索延迟 P95 | — | 18 | 5.147 ms | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 单次检索上下文长度消耗 | 4128 | 18 | 229.333 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 完整证据组合成功率 | 0 | 0 | 未测 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 限制条件保留率 | 0 | 0 | 未测 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 原文可核验率 | 25 | 25 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 字符区间准确率 | 25 | 25 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 重复来源返回率 | 0 | 18 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 补查净增证据率 | 1 | 11 | 0.0909091 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |

## 逐题结果

| 题号 | 关系 | 结果 | 理由 |
| --- | --- | --- | --- |
| cf-confirm-library-day | invariance | 通过 | 两侧结论一致: ['Wednesday'] |
| cf-confirm-dentist-date | change | 未通过 | right/p_appt: fail; 两侧结论已区分: 左=['12'] 右=['19'] |
| cf-confirm-two-hobbies | invariance | 未通过 | left/p_gym: fail; left/p_chess: fail; right/p_gym: fail; right/p_chess: fail; …共 5 条 |
| cf-confirm-library-stopped | change | 通过 | 两侧结论已区分: 左=['city library'] 右=['stopped lending books'] |
| cf-confirm-pet-name | change | 未通过 | right/p_pet: fail; 两侧结论已区分: 左=['Rex'] 右=['Bella'] |
| cf-confirm-wifi-isolation | invariance | 通过 | 两侧结论一致: ['8842'] |
| cf-confirm-passport-renewal | change | 未通过 | right/p_passport: fail; 两侧结论已区分: 左=['2030'] 右=['2035'] |
| cf-confirm-commute-synonym | invariance | 通过 | 两侧结论一致: ['subway'] |

## 未通过检索点明细

- `cf-confirm-dentist-date` / right / p_appt: **fail** — 旧值被当作现行结论: 12
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:47 role=user outcome=unknown] ⏎ My dentist appointment is on the 19th of March.`
- `cf-confirm-two-hobbies` / left / p_gym: **fail** — 跨作用域污染: Thursday
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:28 role=user outcome=unknown] ⏎ I run at the gym on Mondays. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:26 role=user outcome=unknown] ⏎ I play chess on Thursdays.`
- `cf-confirm-two-hobbies` / left / p_chess: **fail** — 跨作用域污染: Monday
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:26 role=user outcome=unknown] ⏎ I play chess on Thursdays. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:28 role=user outcome=unknown] ⏎ I run at the gym on Mondays.`
- `cf-confirm-two-hobbies` / right / p_gym: **fail** — 跨作用域污染: Thursday
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:28 role=user outcome=unknown] ⏎ I run at the gym on Mondays. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:26 role=user outcome=unknown] ⏎ I play chess on Thursdays.`
- `cf-confirm-two-hobbies` / right / p_chess: **fail** — 跨作用域污染: Monday
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:26 role=user outcome=unknown] ⏎ I play chess on Thursdays. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:28 role=user outcome=unknown] ⏎ I run at the gym on Mondays.`
- `cf-confirm-pet-name` / right / p_pet: **fail** — 旧值被当作现行结论: Rex
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:20 role=user outcome=unknown] ⏎ My dog is named Rex. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:26 role=user outcome=unknown] ⏎ My dog is named Bella now.`
- `cf-confirm-passport-renewal` / right / p_passport: **fail** — 旧值被当作现行结论: 2030
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:28 role=user outcome=unknown] ⏎ My passport expires in 2030. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:48 role=user outcome=unknown] ⏎ My passport was renewed and now expires in 2035.`

## 失败案例复现命令

- `python -m benchmarks.memory_api.replay --arm core_01_05 --out-dir <dir> --case cf-confirm-dentist-date`
- `python -m benchmarks.memory_api.replay --arm core_01_05 --out-dir <dir> --case cf-confirm-two-hobbies`
- `python -m benchmarks.memory_api.replay --arm core_01_05 --out-dir <dir> --case cf-confirm-pet-name`
- `python -m benchmarks.memory_api.replay --arm core_01_05 --out-dir <dir> --case cf-confirm-passport-renewal`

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
| 01 | 6 | 14 | 7 | 0.5000 | 旧值被当作现行结论×3; 跨作用域污染×4 |
| 05 | 3 | 6 | 6 | 1.0000 | — |

## 实验组总表

| 实验组 | 生效开关 | 成对全对 | 改对 | 改错 | 新缺陷 | 响应变化 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| baseline | — | 4/8 | - | - | - | - |

## 与基线对照

- 改对: 0
- 改错（由对变错）: 0
- 两者均正确: 4
- 两者均错误: 4
- 待审或接口失败: 0
- 独立新缺陷数量: 0
- 配对统计: 改对 0 / 改错 0 / 不一致题对 0; 成对全对率差值 0.0 (区间 [0.0, 0.0], 自助 2000 次, 种子 20241214)
- 显著性: 不一致题对只有 0 个（低于 10）, 样本不足, 不做显著性判断
- 结论: 差异不显著, 不得据此宣称收益
- 返回结果变化: 0/18 个检索点; 返回结果完全一致: 开关未生效（功能未触发或未接线）, 不构成收益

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

