# 01 × 05 第一轮专项联调验收 · 2026-12-15

**可以进入下一轮联调。** 01 交接文件末行为 `READY_FOR_05` 后，在 hermetic-dmsa 当前共享工作树上运行双方代码，指定联合集 **313 通过，0 失败**。未替换回基线，保留原断言。上轮 [05 总结](05-summary.md) 中两条同版住址冲突阻塞已经解除。暂不变更默认策略或发布配置。

依据为 [01 任务书](01-scope.md)、[05 任务书](05-state.md)、[共享约定](05-contract.md) 及工作区同级 scope-01-1215-results 中的 README.md、events.json 和 joint-01-handoff.md。01 的独立测试结果未并入本次计数。临时 SQLite、进程内 TestClient、确定性逻辑和模拟适配器，未调用真实模型，未接触 06 评测、金标、冻结包或封存题。

## 四项验收

|问题与入口|修复前|本轮实测|
|---|---|---|
|中文姓名，HTTP Add/Search|先后写张明住在北京、张明远住在上海。查张明远会带回北京，倒序也错|正反序各重复查询两次。张明只含北京，张明远只含上海。并列问法保留两地。李华只含天津，陌生长名张明辉不命中短名。Ann 与 Anna、跨用户及普通文本召回通过。按城市检查，正文可能有带句号和不带句号两个来源表示|
|逐字恢复，HTTP 及 SDK|新请求依次发“工作日我喝咖啡。”“工作日改喝牛奶。”“工作日我喝咖啡。”，第三次被判重复，仍是牛奶|HTTP 依次返回咖啡、牛奶、咖啡，重投第二及第三个请求后仍为版本 3，SDK 来源指向第三个请求。另插入周末茶后，两连接同时重投同一恢复请求均返回版本 4，重启重试仍为 4。库内 4 条断言、2 次替换。版本 1、3、4 工作日依次为咖啡、牛奶、咖啡，版本 2 至 4 周末均为茶|
|限期例外，SDK 和历史 SDK|“我喝咖啡。”加“只在四月工作日改喝牛奶。”，03-31、04-01、04-30、05-01 工作日依次为空、牛奶、牛奶、空，周末也会空|消息日期固定 2026-03-12。第二版四日依次为咖啡、牛奶、牛奶、咖啡，周末都为咖啡。五月补录“五月才得知三月工作日改喝豆浆。”后，03-31 工作日按版本 2 看为咖啡，按版本 3 为豆浆，其他三日与周末不变。support_state 0、1、2 均通过，scope_revision 开启|
|同一版本互斥住址，01 写入与 05 状态、交付|一条用户消息两行 Carol lives in Lisbon. 和 Carol lives in Madrid.，首行被判 withdrawn/revoked，仅交付 Madrid|原 test_four_states_and_their_reasons 与 test_gate_keeps_disputed_lines_with_a_header_note 均通过。两个值均 disputed/conflict，保留原文和争议说明。01 新回归覆盖反序、同请求多消息、明确搬家、后续替换及重启|

日期矩阵的工作日和周末取自问题给出的 guard，日历坐标只限定有效期。历史用 `mem.temporal.search(..., as_of=AsOf(revision=...), valid_at=...)`，指定日当前视图用 `mem.search(..., valid_at=...)`。HTTP 只证明正常请求的当前查询和重试，未增加指定日期或版本的必填字段。新增测试使用显式实验策略，效果不能外推到默认关档。

## 根因、文件与协作边界

05 本轮仅修改以下共享代码并新增 tests/test_joint_01_05.py，共 7 个参数化测试实例。

- src/dmsa/memory/adapters/text.py 原先直接使用中文子串候选。改成逐个出现位置匹配最长已知主体，保留单独出现的短名，对住址提问中疑似陌生长名的短前缀做保守过滤。没有姓名常量。
- src/dmsa/memory/coding/write_service.py 在判重后核对相同作用域和用户原文的来源是否已有 REPLACE 或 RETRACT。逐字重申已失效来源允许重新入库，仍沿用请求载荷检查和事务内请求幂等。普通重复和跨作者冲突保持原路径。
- src/dmsa/memory/kernel/support_revision.py 在同一 known_rev 上将 valid_at 和 guard 一起传入 01。宽视图仅用于识别应屏蔽的原文，保留越界原因。
- src/dmsa/memory/coding/search_flow.py 单修日期仍会空，因稀疏搜索只命中含“工作日”的例外或没有周末候选。对明确主体且带条件的偏好查询，按可见断言与原文区间补充相交切片，再走相同的时序、状态、排名和装包检查。受候选上限和 500 个断言标识上限约束。

01 负责 coding/scope_reconcile.py、coding/scope_store.py、kernel/scope_revision.py 和 tests/test_scope_joint_01.py 的本轮改动，修正同一版本的行序误撤销、明确搬家语义和周期例外说明。05 未写入这些文件或 01 独占的 scope_guards.py。

## 可复跑命令与结果

在 hermetic-dmsa 目录用 PowerShell 执行，覆盖率文件使用独立随机临时路径。

```powershell
$env:PYTHONPATH=(Resolve-Path src).Path
$env:PYTHONUTF8='1'
$env:COVERAGE_FILE=Join-Path $env:TEMP ('joint05-'+[guid]::NewGuid())
$py='.venv/Scripts/python.exe'
$f=@('src/dmsa/memory/adapters/text.py','src/dmsa/memory/coding/write_service.py','src/dmsa/memory/kernel/support_revision.py','src/dmsa/memory/coding/search_flow.py','tests/test_joint_01_05.py')
$cases=@((Get-ChildItem tests/test_scope*.py).FullName)+@((Get-ChildItem tests/test_claim*.py).FullName)+@((Get-ChildItem tests/test_support*.py).FullName)+@('tests/test_fact_temporal_replay.py','tests/test_joint_01_05.py')
& $py -B -m coverage run --branch -m pytest -q -o addopts= -p no:cacheprovider --tb=short @cases
& $py -B -m coverage report --fail-under=80 $f[0..3]
.venv/Scripts/ruff.exe check @f
.venv/Scripts/mypy.exe --strict --cache-dir=nul --follow-imports=silent @f
git diff --check -- @f
& $py -B -m pytest -o addopts= -p no:cacheprovider -q --tb=short tests/test_memory_governance.py tests/test_noise_guard.py tests/test_team_conflicts.py tests/test_fact_supersede.py tests/test_fact_support.py tests/test_joint_01_05.py tests/test_support_rules.py::test_gate_keeps_disputed_lines_with_a_header_note tests/test_support_state.py::test_four_states_and_their_reasons
```

- 规定联合集 313 通过、0 失败。附加检查 61 通过、0 失败，涵盖判重、噪声、团队冲突和事实支持，包含重复用例，不与 313 相加。
- 共享模块语句与分支合计覆盖 82%。text.py 78%，write_service.py 72%，support_revision.py 92%，search_flow.py 87%。定向合计达到 80%，未运行全仓门禁。
- 05 四个共享文件与新增测试的 Ruff、严格 mypy 通过。差异空白检查通过，Git 提示工作树换行转换。pytest-asyncio 提示默认事件循环作用域将变化。

## 风险和回退

姓名识别依赖已有主体和问句边界，未穷举别名、歧义分词和长距离指代。并发覆盖同进程两个连接，未测跨进程压力、真实网络、模型或大库时延。历史误撤销和被拒绝写入的消息不会因升级自动恢复。缺失原件不得推造。无需数据库迁移。

回退时先关闭实验入口，核对后续并行改动，只逆转上述 05 四个文件本轮差异与新增测试，特别保留 search_flow.py 先前的清除代次检查和旧库历史下界。01 增量由其负责人按交接文档单独回退。保留当前库、清除代次和请求历史，不用旧库覆盖，不恢复已清除数据。在新临时库重新执行联合命令，任一硬例失败则停止推进相关读取路径。
