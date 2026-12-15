# 反事实评测报告 · 原始系统基线

- 实验组: `baseline` — 当前工作副本的原始双接口行为, 作为一切对照的参照。
- 可用性: 可用 
- 源码版本: `d0c033f99d7533eadf3fef6ec1b7f983bf9e97b6` （分支 `codex/dmsa-memory-20261205`）
- 基线性质: dirty_worktree_snapshot （未跟踪源码文件 96 个, 源码摘要 `fb26940c545f1962`）
- 工作副本: **含未提交改动** — 工作副本含未提交改动: 该结果只能作为「当前副本基线」, 不能当作未改动前的原始系统基线
- 运行环境: Python 3.12.11 / Windows-11-10.0.26300-SP0 / SQLite 3.50.4
- 输入摘要: `9ed8b4520771850a`（24 题）, 答案摘要 `7a3bfdb17168f035`
- 评分器版本: `memory-api-judge/1.0.0`
- 产品实例实测开关: {'scope_revision': 0, 'support_state': 0, 'recheck': 0, 'evidence_sets': 0, 'source_span': 0} → 生效: 无（全关）
- official_score: `null`（local_proxy_not_official）

## 指标

| 指标 | 分子 | 分母 | 取值 | 适用范围 | 异常处理 |
| --- | ---: | ---: | ---: | --- | --- |
| 成对全对率 | 14 | 24 | 0.583333 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 逐点判定通过率 | 35 | 52 | 0.673077 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 必要证据覆盖率 | 52 | 52 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 首条有效率 | 36 | 52 | 0.692308 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 旧值未标注混入率 | 9 | 52 | 0.173077 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 跨作用域污染率 | 10 | 52 | 0.192308 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 越权返回率 | 0 | 52 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 空返回率 | 0 | 52 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 待审率 | 0 | 52 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 接口失败率 | 0 | 52 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 历史回看正确率 | 1 | 1 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 检索延迟中位数 | — | 52 | 3.388 ms | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 检索延迟 P95 | — | 52 | 5.518 ms | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 单次检索上下文长度消耗 | 19293 | 52 | 371.019 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 完整证据组合成功率 | 3 | 4 | 0.75 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 限制条件保留率 | 1 | 2 | 0.5 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 原文可核验率 | 97 | 97 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 字符区间准确率 | 84 | 84 | 1 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 重复来源返回率 | 0 | 52 | 0 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |
| 补查净增证据率 | 6 | 35 | 0.171429 | 全部已执行的检索点 | 分母为 0 时记未测; 接口失败与待审计入分母但单列 |

## 逐题结果

| 题号 | 关系 | 结果 | 理由 |
| --- | --- | --- | --- |
| cf-move-paraphrase | invariance | 未通过 | right/p_now: fail; 两侧结论一致: ['Berlin'] |
| cf-move-destination | change | 通过 | 两侧结论已区分: 左=['Berlin'] 右=['Rome'] |
| cf-history-view | history | 通过 | 两侧结论已区分: 左=['Paris'] 右=['Berlin'] |
| cf-preference-order | invariance | 未通过 | left/p_weekday: fail; left/p_weekend: fail; right/p_weekday: fail; right/p_weekend: fail; …共 5 条 |
| cf-user-isolation | invariance | 通过 | 两侧结论一致: ['Berlin'] |
| cf-gap-then-support | support_added | 通过 | 补足依据后给出结论: ['business class'] |
| cf-policy-amount | change | 未通过 | left/p_limit: fail; right/p_limit: fail; 两侧结论已区分: 左=['500'] 右=['600'] |
| cf-weekday-correction | change | 未通过 | left/p_weekday: fail; right/p_weekday: fail; 两侧结论已区分: 左=['coffee'] 右=['milk'] |
| cf-duplicate-relay | invariance | 通过 | 两侧结论一致: ['Berlin'] |
| cf-recheck-net-new | invariance | 通过 | 两侧结论一致: ['650'] |
| cf-recheck-scope | invariance | 通过 | 两侧结论一致: ['500'] |
| cf-sets-complementary | invariance | 通过 | 两侧结论一致: ['500', '650'] |
| cf-sets-duplicate | invariance | 通过 | 两侧结论一致: ['650'] |
| cf-sets-negation | invariance | 未通过 | left/p_limit: fail; right/p_limit: fail; 两侧结论一致: ['500'] |
| cf-sets-budget | invariance | 通过 | 两侧结论一致: ['500'] |
| cf-span-long-message | stable | 通过 | 同一输入两侧结论一致: ['500'] |
| cf-span-repeat | invariance | 通过 | 两侧结论一致: ['ABC'] |
| cf-span-denied | invariance | 通过 | 两侧结论一致: ['12345'] |
| cf-span-boundary | invariance | 通过 | 两侧结论一致: ['CACHE:key/1'] |
| cf-scope-exception-window | change | 未通过 | right/p_limit: fail; 两侧结论已区分: 左=['650'] 右=['500'] |
| cf-state-dependent-chain | change | 未通过 | right/p_book: fail; 两侧结论已区分: 左=['allows business class'] 右=['cancelled'] |
| cf-state-validity-gate | stable | 未通过 | left/p_now: fail; right/p_now: fail; 同一输入两侧结论一致: ['Berlin'] |
| cf-recheck-conflict | stable | 未通过 | left/p_limit: fail; right/p_limit: fail; 同一输入两侧结论一致: ['600'] |
| cf-sets-crowded-budget | change | 未通过 | 应改变但两侧结论相同: ['500', '650']; 两侧逐点判定通过, 但关系判定失败 |

## 未通过检索点明细

- `cf-move-paraphrase` / right / p_now: **fail** — 旧值被当作现行结论: Paris
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:21 role=user outcome=unknown] ⏎ Alice lives in Paris. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:22 role=user outcome=unknown] ⏎ Alice moved to Berlin.`
- `cf-preference-order` / left / p_weekday: **fail** — 跨作用域污染: tea
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:32 role=user outcome=unknown] ⏎ I like drinking tea on weekends. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:35 role=user outcome=unknown] ⏎ I like drinking coffee on weekdays.`
- `cf-preference-order` / left / p_weekend: **fail** — 跨作用域污染: coffee
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:32 role=user outcome=unknown] ⏎ I like drinking tea on weekends. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:35 role=user outcome=unknown] ⏎ I like drinking coffee on weekdays.`
- `cf-preference-order` / right / p_weekday: **fail** — 跨作用域污染: tea
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:35 role=user outcome=unknown] ⏎ I like drinking coffee on weekdays. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:32 role=user outcome=unknown] ⏎ I like drinking tea on weekends.`
- `cf-preference-order` / right / p_weekend: **fail** — 跨作用域污染: coffee
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:35 role=user outcome=unknown] ⏎ I like drinking coffee on weekdays. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:32 role=user outcome=unknown] ⏎ I like drinking tea on weekends.`
- `cf-policy-amount` / left / p_limit: **fail** — 跨作用域污染: 900
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:40 role=user outcome=unknown] ⏎ Domestic travel hotel limit is 500 yuan. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:40 role=user outcome=unknown] ⏎ Overseas travel hotel limit is 900 yuan.`
- `cf-policy-amount` / right / p_limit: **fail** — 旧值被当作现行结论: 500; 跨作用域污染: 900
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:40 role=user outcome=unknown] ⏎ Domestic travel hotel limit is 500 yuan. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:40 role=user outcome=unknown] ⏎ Overseas travel hotel limit is 900 yuan. ⏎ [request=2 session=s message=5cb6980d83e7b4b81`
- `cf-weekday-correction` / left / p_weekday: **fail** — 跨作用域污染: tea
  - 返回正文: `[request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:24 role=user outcome=unknown] ⏎ On weekends I drink tea. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:27 role=user outcome=unknown] ⏎ On weekdays I drink coffee.`
- `cf-weekday-correction` / right / p_weekday: **fail** — 旧值被当作现行结论: coffee; 跨作用域污染: tea
  - 返回正文: `[request=2 session=s message=5cb6980d83e7b4b8164792ff22b8ea7bdf4b48b276cb2be0983a1768af2d6bbf chars=0:65 role=user outcome=unknown] ⏎ I drink milk on weekdays now, no more coffee; weekends unchanged. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:27 role=user outcome=unknown] ⏎ On weekdays I drink coffee. ⏎ [request=1 session=s message=88133`
- `cf-sets-negation` / left / p_limit: **fail** — 跨作用域污染: 900
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:44 role=user outcome=unknown] ⏎ The domestic travel hotel limit is 500 yuan. ⏎ [request=2 session=s message=5cb6980d83e7b4b8164792ff22b8ea7bdf4b48b276cb2be0983a1768af2d6bbf chars=0:44 role=user outcome=unknown] ⏎ The overseas travel hotel limit is 900 yuan. ⏎ [request=1 session=s message=88133003c`
- `cf-sets-negation` / right / p_limit: **fail** — 跨作用域污染: 900; 限制条件丢失: does not apply
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:44 role=user outcome=unknown] ⏎ The domestic travel hotel limit is 500 yuan. ⏎ [request=2 session=s message=5cb6980d83e7b4b8164792ff22b8ea7bdf4b48b276cb2be0983a1768af2d6bbf chars=0:44 role=user outcome=unknown] ⏎ The overseas travel hotel limit is 900 yuan.`
- `cf-scope-exception-window` / right / p_limit: **fail** — 旧值被当作现行结论: 650
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:44 role=user outcome=unknown] ⏎ The domestic travel hotel limit is 500 yuan. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:59 role=user outcome=unknown] ⏎ For April 2025 the domestic travel hotel limit is 650 yuan.`
- `cf-state-dependent-chain` / right / p_book: **fail** — 旧值被当作现行结论: allows business class
  - 返回正文: `[request=2 session=s message=5cb6980d83e7b4b8164792ff22b8ea7bdf4b48b276cb2be0983a1768af2d6bbf chars=0:63 role=user outcome=unknown][symbol=for] ⏎ The employee policy allows business class for senior employees. ⏎ [request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:45 role=user outcome=unknown][symbol=needs] ⏎ Business class needs the trip to be appr`
- `cf-state-validity-gate` / left / p_now: **fail** — 旧值被当作现行结论: Paris
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:54 role=user outcome=unknown] ⏎ Alice lives in Paris from 2020-01-01 until 2024-06-01. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:22 role=user outcome=unknown] ⏎ Alice moved to Berlin.`
- `cf-state-validity-gate` / right / p_now: **fail** — 旧值被当作现行结论: Paris
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:54 role=user outcome=unknown] ⏎ Alice lives in Paris from 2020-01-01 until 2024-06-01. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:22 role=user outcome=unknown] ⏎ Alice moved to Berlin.`
- `cf-recheck-conflict` / left / p_limit: **fail** — 旧值被当作现行结论: 500
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:44 role=user outcome=unknown] ⏎ The domestic travel hotel limit is 500 yuan. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:44 role=user outcome=unknown] ⏎ The domestic travel hotel limit is 600 yuan.`
- `cf-recheck-conflict` / right / p_limit: **fail** — 旧值被当作现行结论: 500
  - 返回正文: `[request=0 session=s message=80136ffa90d787750c8d71cc47cf2bf584656dbfd27b9c05512aeeda9e8edb07 chars=0:44 role=user outcome=unknown] ⏎ The domestic travel hotel limit is 500 yuan. ⏎ [request=1 session=s message=88133003cd00cab61003fdeea6457a3d5c49e916ba3c59d969c3589a7d05bbbd chars=0:44 role=user outcome=unknown] ⏎ The domestic travel hotel limit is 600 yuan.`

## 失败案例复现命令

- `python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --case cf-move-paraphrase`
- `python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --case cf-preference-order`
- `python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --case cf-policy-amount`
- `python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --case cf-weekday-correction`
- `python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --case cf-sets-negation`
- `python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --case cf-scope-exception-window`
- `python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --case cf-state-dependent-chain`
- `python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --case cf-state-validity-gate`
- `python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --case cf-recheck-conflict`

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
| 01 | 7 | 16 | 6 | 0.3750 | 旧值被当作现行结论×4; 跨作用域污染×8 |
| 02 | 4 | 8 | 6 | 0.7500 | 旧值被当作现行结论×2 |
| 03 | 5 | 10 | 8 | 0.8000 | 跨作用域污染×2; 限制条件丢失×1 |
| 04 | 4 | 8 | 8 | 1.0000 | — |
| 05 | 11 | 24 | 17 | 0.7083 | 旧值被当作现行结论×6; 跨作用域污染×2 |

## 实验组总表

| 实验组 | 生效开关 | 成对全对 | 改对 | 改错 | 新缺陷 | 响应变化 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| baseline | — | 14/24 | - | - | - | - |
| ablation_01 | support_state,recheck,evidence_sets,source_span | 17/24 | 3 | 0 | 0 | 14/52 |
| ablation_05 | scope_revision,recheck,evidence_sets,source_span | 14/24 | 0 | 0 | 0 | 10/52 |
| core_01_05 | scope_revision,support_state | 17/24 | 3 | 0 | 0 | 4/52 |
| core_02 | scope_revision,support_state,recheck | 17/24 | 3 | 0 | 0 | 11/52 |
| core_03 | scope_revision,support_state,evidence_sets | 17/24 | 3 | 0 | 0 | 5/52 |
| core_04 | scope_revision,support_state,source_span | 17/24 | 3 | 0 | 0 | 6/52 |
| full | scope_revision,support_state,recheck,evidence_sets,source_span | 17/24 | 3 | 0 | 0 | 14/52 |
| only_01 | scope_revision | 14/24 | 0 | 0 | 0 | 0/52 |
| only_02 | recheck | 14/24 | 0 | 0 | 0 | 7/52 |
| only_03 | evidence_sets | 14/24 | 0 | 0 | 0 | 1/52 |
| only_04 | source_span | 14/24 | 0 | 0 | 0 | 2/52 |
| only_05 | support_state | 17/24 | 3 | 0 | 0 | 4/52 |

## 重复运行一致性

- 结论: 两次运行结果一致

## 归档诊断样例差异（归档 actual 不是标准答案）

- 组数: 7, 检索次数: 34, 与归档不一致: 9
- `diag-before` / q0: 与归档一致
- `diag-before` / q1: 与归档不一致（归档是旧实现输出, 不判对错）
- `diag-coexist` / q0: 与归档一致
- `diag-coexist` / q1: 与归档不一致（归档是旧实现输出, 不判对错）
- `diag-coexist` / q2: 与归档一致
- `diag-coexist` / q3: 与归档不一致（归档是旧实现输出, 不判对错）
- `diag-coexist` / q4: 与归档一致
- `diag-coexist` / q5: 与归档一致
- `diag-reverse` / q0: 与归档一致
- `diag-reverse` / q1: 与归档不一致（归档是旧实现输出, 不判对错）
- `diag-reverse` / q2: 与归档一致
- `diag-reverse` / q3: 与归档不一致（归档是旧实现输出, 不判对错）
- `diag-update` / q0: 与归档不一致（归档是旧实现输出, 不判对错）
- `diag-update` / q1: 与归档不一致（归档是旧实现输出, 不判对错）
- `diag-update` / q2: 与归档不一致（归档是旧实现输出, 不判对错）
- `diag-update` / q3: 与归档不一致（归档是旧实现输出, 不判对错）
- `diag-update` / q4: 与归档一致
- `diag-update` / q5: 与归档一致
- `diag-move` / q0: 与归档一致
- `diag-move` / q1: 与归档一致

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
| only_01 | 第六阶段 | 可用 | — |
| only_02 | 第六阶段 | 可用 | — |
| only_03 | 第六阶段 | 可用 | — |
| only_04 | 第六阶段 | 可用 | — |
| only_05 | 第六阶段 | 可用 | — |

## 复现

```powershell
python -m benchmarks.memory_api.replay --arm baseline --out-dir <dir> --repeat 2
```

