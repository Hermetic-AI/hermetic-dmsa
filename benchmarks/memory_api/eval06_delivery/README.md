# 06 反事实评测开发总结与测试结果

2026-12-15 · D1–D6 开发回归 · official_score = null

## 验收结论

104 项通过，0 失败，0 跳过。11 个改动模块的行与分支综合覆盖率 89.97%，门槛 80%。Ruff 与 mypy 检查 17 个文件通过。单跑原始 43 项时，43 项均通过，项目默认按整个 dmsa 产品计算的覆盖率只有 25.78%，该命令因 80% 门槛退出失败。未改项目配置，未跑全仓测试。见 [定向测试](tests.log) 和 [产品覆盖率](product-coverage.log)。

28 批旧记录先用冻结 V1 逐题、逐点、逐指标复验，再用 V2 重判。旧摘要只有首侧实际开关，逐侧配置不可追溯。双判只用于回归诊断，不能参与排名。另在同一份隔离代码快照里完成 28 次已见题回放及 8 次修订开发集回放。合计 36 次，3,860 次 Add/Search，568 条题对运行记录。每份结果的原始记录、判定和基础指标再次离线核对通过。重复和不同档位不扩充样本量。

| 全开组 | 冻结 V1 评旧记录 | V2 评同一记录 | V2 评新回放 |
|---|---:|---:|---:|
| 已见开发集，哈希种子 0 | 23/24 | 21/24 | 21/24 |
| 已见确认集 | 6/8 | 7/8 | 7/8 |
| 已见附加集 | 2/2 | 2/2 | 2/2 |
| 修订开发集 | 不适用 | 不适用 | 23/25 |

同记录 368 条中，牙医日期 8 条由错转对，空档及预算关系 24 条由对转错，336 条不变。锁定 V2 后，相同输入的旧记录与最终快照重跑，368 条题对通过状态都没变。这不代表返回文本或性能完全相同。修订集换题且改分母，不能把 21/24 到 23/25 说成产品提分。

修订开发集按题族先算再等权平均，全开为 91.03%，逐题为 23/25。同版本五开关全关 14/25，全开相对全关 9 W、0 L、16 平。核心 01+05 也为 23/25。首条独立正确 42/53，整列未标旧值 0/54，必要组覆盖 58/58，必要组全齐 53/53，允许空档命中 0/1。错误、未决、缺失均 0/54。171 次操作合计 1293.574 ms，Search P95 14.176 ms，含来源头共 12,907 字符，50 个 SQLite 主文件共 28,434,432 字节。耗时是同进程 TestClient 测量，未计网络、建库和进程启动。未测模型费用与补查净增，不能据此调整默认策略。

## 缺陷与修复

| 输入或场景 | V1 实测 | V2 实测 |
|---|---|---|
| 两个必要组，HTTP 200 空数组 | fail，覆盖 1/1 | fail，覆盖 0/2 |
| 同题 HTTP 错误 | error，覆盖 1/1 | error，覆盖 0/2 |
| cf-gap-then-support 仅右侧 Search | 整题通过 | 不通过，操作数 1/5，不可比 |
| [request=12]19日，要求 19 禁 12 | fail | pass |
| [source=abc19]、119th、19元，分别判日期 | 均 pass | 均 fail |
| [预约19日] | pass | pass，括号保留 |
| 12日已作废，当前19日 | fail | pass |

[最小实测输出](minimal.txt) · [逐题差异与原因](cases.csv) · [分组汇总](summary.csv) · [题族配对](families.csv) · [旧记录重判](dual.json)

- 原重算只收 Search，再按键覆盖。缺失和合法空数组混在一起。现在按冻结题单顺序展开两侧 Add/Search，核对运行、策略、实测开关、编号、原始请求和摘要。Add 校验成功标志与完整回执摘要，Search 校验状态、数组、数量和响应摘要。错位整卷拒绝对齐，缺失率含无法核实的点。单次请求失败保留受影响点及全部分母。run_incomplete=1 时拒绝组间比较，CLI 的 completed 只表示执行结束。离线已知目标组时传 expected_policy 和 expected_run，避免整卷替换被误认为本组。
- 原首条只要含任一组就通过，覆盖按未填写的 missing_groups 算满分。现在必要组逐组确认，替代组只计一次，历史、争议不冒充现行。首条独立判全套条件，整列另查污染。required_complete_rate 表示必要组全齐，旧 complete_evidence_set_rate 保留为可选组齐备指标。无必要组的题单列，只有预标允许且确实返回空数组才能通过。失败、待审和未执行保留分母。
- 已知来源头、紧邻 path/symbol 与正文分开。按完整数字、单位、日期上下文、分句历史和争议标记判断。星期支持复数。不变关系比较共同查询的完整结论集合，额外隔离探针独立评分。确定性词法规则覆盖本次标注语言，不能泛化到任意新模板，新增单位、时间或可接受拒答需预登记。
- 每侧空库，组内显式覆盖并恢复五个开关，逐侧用 /status 核实，评分只用 Add/Search。组间新进程，独立快照避免并行开发漂移。原始组是同版本开关对照，未取得创新接入前可运行版本。没有真实模型、生产库、论文库和业务改动。

## 审题及未解决项

独立审题在查看回放输出前完成。旧 cf-sets-crowded-budget 两侧必要组相同却要求改变，V1 原样保留。V2 主指标是两侧全部探针及关系同时通过的题对率，另报题族宏平均。两道替换题均不允许空档。第一题只换发票结算日，要求国内默认 500 元和北京四月 650 元保持不变，禁 800 元和金额互换。第二题只换提问类型，普通出差 650 元、培训 500 元，禁止本类型的另一金额。原文含两类金额时按类型绑定，不因同时出现而误拒。元与 yuan 等价。新借阅族固定读者和书种，只改 14 天与 21 天，禁对侧期限，天与 days 等价。见 [V2 输入](v2/dev_cases.jsonl)、[预期](v2/dev_gold.jsonl)、[独立新族](v2/loan_cases.jsonl) 和 [新族预期](v2/loan_gold.jsonl)。新族只检查结构和重建，未回放产品。

全开未过的最小复现如下。直接在下方单题命令中替换题号即可。

1. cf-gap-then-support 左侧只写去柏林开会，问商务舱是否获批，实际返回出行原文。未提供许可，也不是空数组。现有标注未授权其他拒答形式。
2. cf-sets-budget 左侧只要求 500，右侧要求 500 与 650，两点均通过，但共同查询的结论集合不一致。保留这个独立的标注争议，待另行审题，不放宽关系。
3. 已见确认集 cf-confirm-two-hobbies 问健身日，首条 Mondays 正确，后条混入下棋 Thursdays，整列范围失败。复现时改用 --suite confirmation 并去掉 --cases、--gold。

只核对公开计划、旧回放清单及本轮记录。计划记载交接种子已生成未评测，未找到可证明所有会话使用情况的全局台账。本次未读取封存题或使用交接种子。D13–D15 由独立复验者核对使用记录、确认首次使用后执行。开发集及附加集均为已见题。独立新族仅 1 对，尚未做大样本推断。

## 复现及回退

在 hermetic-dmsa 下运行。所有新输出指定新目录。Windows PowerShell 示例。

~~~powershell
$py = (Resolve-Path .venv/Scripts/python.exe).Path
$env:PYTHONPATH = "$PWD;$PWD/src"
$env:PYTHONUTF8 = '1'
$d = 'benchmarks/memory_api/eval06_delivery'
$out = Join-Path $env:TEMP ('eval06-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $out | Out-Null
& $py -B -m benchmarks.memory_api.corpus --v2 "$out/v2"
& $py -B tests/test_memory_api_eval06_dual.py $out
& $py -B -m benchmarks.memory_api.replay --cases "$out/v2/dev_cases.jsonl" --gold "$out/v2/dev_gold.jsonl" --arm full --out-dir "$out/one" --case cf-gap-then-support
& $py -B tests/test_memory_api_eval06_matrix.py "$out/runs"
& $py -B tests/test_memory_api_eval06_report.py $out "$out/runs/matrix.zip"
$env:COVERAGE_FILE = "$out/.coverage"
$mods = 'arms','cli_run','compare','corpus','judge','metrics','metrics_extra','relation','replay','spec','verdicts' | ForEach-Object {"--cov=benchmarks.memory_api.$_"}
& $py -B -m pytest -o addopts= -q -p no:cacheprovider tests/test_memory_api_judge.py tests/test_memory_api_eval06.py tests/test_memory_api_eval06_dual.py tests/test_memory_api_eval06_report.py @mods --cov-branch --cov-report=term --cov-fail-under=80
~~~

[原版冻结包](v1.zip) 与 [逐文件校验](v1.sha256.json) 含评测代码、旧题、预期、旧测试和 28 份原始记录、配置、裁判输出。历史产品版本仅有原计划中的部分摘要。[最终回放包](accepted/matrix.zip) 含 snapshot.json、36 组原始记录和结果。summary 的 V1_old、V2_old、V2_new 分别对应旧判、同记录新判、新回放新判。cases 中 W 表示后者由错转对，L 相反，NA 表示没有同输入参照。vs_off 与 families 的 W/L 参照同套五开关关闭组，哈希种子 1 和 42 仅作稳定性检查，参照仍是种子 0。

改动限 benchmarks/memory_api 下上述 11 个模块、此交付目录与 tests/test_memory_api_judge.py、tests/test_memory_api_eval06*.py。依赖现有 FastAPI TestClient、CodingMemory、开关加载与状态路由、原有 gold_models、markers、spec_gold、factors 和 CLI 报告层。外部 Add/Search 无新增字段。回退时先在临时目录解压 V1，核对 v1.sha256.json，逐个对比 11 个模块与旧测试。只撤回本轮差异，保留并行修改。新增测试与交付包另行归档，不覆盖旧题、旧答案或产品文件。
