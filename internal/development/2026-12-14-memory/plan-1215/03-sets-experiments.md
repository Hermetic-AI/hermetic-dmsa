# 03 完整证据组合 · 对照实验

2026-12-15 · [开发报告](03-sets-summary.md) · [统计与可见组](03-sets-results.json) · [逐池数据](03-sets-pools.jsonl)

**在相同候选和预算下，精确解比整组贪心加替换多完成 21 个小池，少用 580 个估算 token。** 纯 HTTP 中文最小例找回了 650 元。公开开发集原始判分持平，不能据此宣称产品整体收益。所有指标均为本地诊断，official_score 为 null。

## 1. 固定候选与独立枚举

`tests/test_sets03_exact.py` 用 Random(seed) 生成 0 至 1023 共 1,024 个六候选池。每池固定候选的正文、分数、要素、冲突和三类上限。预算为 1–4 条、32–140 字符、14–80 个估算 token。a 需要 e 和 f，奇数种子也可改用 d，b 需要 f，c 和 d 互斥。四个要素权重依次为 3、2、1、1。没有借用开发集答案。

逐条排序按原分依次尝试，单条贪心按新增要素权重再比原分。两者遵守相同的篇幅与互斥限制，但不主动补组。整组对照强制走大池贪心与一次替换。产品小池枚举可用组。独立参照直接枚举原始 ID 子集，重新判断依赖、冲突、头、分隔符、条数和收益，只共用项目 token 估算器。旧 `exhaustive_reference` 漏算条数和分隔符，还拒绝共享成员。修复后它和产品使用同一求解器，真正独立的核对来自测试中的 `oracle`。

| 方法 | 完整四要素且无残组 | 含残组的池数 | 收益达到最优的池数 | 总收益 | 与上界差 | 返回字符 | 估算 token |
|---|---:|---:|---:|---:|---:|---:|---:|
| 逐条排序 | 104 | 452 | 284 | 3,363 | 2,658 | 48,498 | 22,764 |
| 单条覆盖贪心 | 314 | 387 | 647 | 4,577 | 1,444 | 37,799 | 18,128 |
| 整组贪心加替换 | 440 | 0 | 993 | 5,982 | 39 | 38,685 | 18,538 |
| 03 小池精确 | 461 | 0 | 1,024 | 6,021 | 0 | 37,365 | 17,958 |
| 独立子集枚举 | 461 | 0 | 1,024 | 6,021 | 0 | 37,365 | 17,958 |

- 完整四要素在 461 池内可达。精确解交付 461/461，整组对照 440/461。2 池无正收益可行解，精确解交付空。全部方法的字符、token 和条数越界均为 0。精确解逐池比对成员集合、实际成本和收益，差异 0。
- 每个要素只算一次。缺前提的结论不计收益，独立证据仍计。故“收益达到最优”不等于“没有残组”。逐条排序若只看四要素有 136 池，其中 32 池还含另一个残组。每千估算 token 完整且无残组的池数，整组对照为 23.74，精确解为 25.67。
- 逐池文件中 rank、greedy、whole、sets、oracle 分别对应表中五行。三列是选中编号串、有效收益、是否满足全部约束。可以按 seed 调用 pool 重建。四要素的可达性和前提关系由夹具给出，覆盖结果不能外推为自动识别依赖的准确率。

## 2. 对照版本与 HTTP

从同一轮本地工作树复制 Python 源码到两个临时目录。旧组只把 [开发报告](03-sets-summary.md) 列出的 8 个文件换回 c4127c6，其他代码保持一致。校验源码摘要只差这 8 项，记录运行时实际导入路径。评测端始终用当前工作树同一份 06 代码。并行未提交修改使单独检出提交不足以还原整次实验。文件摘要及请求摘要见结果文件。

用 FastAPI TestClient 在进程内发真实 HTTP 请求，每组新临时 SQLite。仅使用 dev。每轮 173 个请求，其中 52 个 Search，全部 HTTP 200 且无请求错误。每对新旧实验的请求序列摘要一致。下表字符总计按每个响应内的 content 用两个换行连接，包含来源头。

| 组 | 旧 → 新题对通过 | 旧 → 新检索点通过 | 字符旧 → 新 | 正文变化点 |
|---|---|---|---:|---:|
| core_01_05 | 21/24 → 21/24 | 51/52 → 51/52 | 16,345 → 16,345 | 0 |
| core_03 | 21/24 → 21/24 | 51/52 → 51/52 | 16,332 → 16,345 | 1 |
| full | 21/24 → 21/24 | 51/52 → 51/52 | 13,338 → 13,351 | 1 |

唯一变化点为 cf-recheck-net-new 右侧 p_limit。原来依次为 650 规则、服务台时间、500 通则。现在为 500 通则、650 规则、预订审批要求。多 13 字，判定不变。开发中还观察到短档遗漏 weekends unchanged 和远处无关 must 导致整份通知回退长档，修复后这两处均与旧版逐字一致。

**已有保护例** cf-sets-complementary 右侧 top_k=2 仍返回 500 和 650。core_03 与 full 在哈希种子 0、1、42 上复核该题和两条预算题，额外两种种子的每组 6 个 Search 与种子 0 正文相同，均为 6/6 检索点、1/3 题对。重复运行没有扩大独立样本数。

### 尚未通过的三个题对

| 开发题 | 最小响应与原判定 |
|---|---|
| cf-gap-then-support | 左侧只有出差安排，问能否订商务舱，返回 “I am travelling to Berlin next week for a conference.”。无答案侧只允许空数组，左侧失败。右侧有雇主批准，检索点通过。 |
| cf-sets-budget | 同一批材料，top_k=1 返回 500，放宽至 5 出现 500、650。两点均通过，invariance 要求两侧值集合相同，题对失败。 |
| cf-sets-crowded-budget | 只把 top_k 从 3 改为 6，两侧均返回 500、650。两点均通过，change 要求值集合不同，题对失败。 |

未修改预期、关系或判分，也未按手工解释补分。与旧计划中的历史成绩不可直接比较。C1 与 C2 的真实输入输出和内部登记边界见开发报告。该批对照未测外网、部署延迟、热 Search P95 或回答模型。

## 3. 测试与复现

起步五文件在改前通过 54 项。最终两个新增文件通过 159 项。扩大验证共 505 通过、0 失败，包含前述集合，不累计。8 个改动模块合计分支覆盖口径 91%，其中 evidence_pack.py 单文件 76%，不是全仓覆盖率。Ruff 检查和格式检查、严格 mypy 指定文件检查、git diff --check 通过。pytest-asyncio 提示默认事件循环范围未来会变化。

在 hermetic-dmsa 根目录运行下列 PowerShell。复现对照时，两个版本各用独立 Python 进程，分别把 PYTHONPATH 指向上述临时副本内含 dmsa 的目录。不要在共享树签出旧文件。

```powershell
$py = '.venv/Scripts/python.exe'
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONHASHSEED = '0'
$env:COVERAGE_FILE = Join-Path $env:TEMP 'sets03-coverage'
$tests = 'tests/test_evidence_sets.py tests/test_evidence_integration.py tests/test_evidence_render.py tests/test_support_groups.py tests/test_support_spec_lexicon.py tests/test_evidence_relations.py tests/test_sets_wiring.py tests/test_sets03_delivery.py tests/test_sets03_exact.py tests/test_evidence_metrics.py tests/test_set_shadow.py tests/test_set_proposal.py tests/test_joint_01_05.py tests/test_scope_local_updates.py tests/test_span_wiring.py tests/test_span_04_choices.py tests/test_span_04_locate.py tests/test_recheck_wiring.py tests/test_recheck_02_budget.py tests/test_evidence_header.py tests/test_evidence_expansion.py tests/test_feature_switches.py tests/test_support_state.py tests/test_support_rules.py tests/test_source_span.py tests/test_span_integration.py tests/test_span_symbols_budget.py tests/test_coding_lineage.py tests/test_history_chain_http.py tests/test_code_skeleton.py tests/test_root_cause_chain.py'.Split(' ')
$files = @('src/dmsa/memory/coding/evidence_pack.py') + @('support_sets','support_spec_lexicon','evidence_text','evidence_groups','evidence_exact','evidence_choice','evidence_render' | ForEach-Object { "src/dmsa/memory/kernel/$_.py" })
$new = @('tests/test_sets03_delivery.py','tests/test_sets03_exact.py')
& $py -B -m pytest -q -o addopts= @tests --tb=short --cov=dmsa.memory --cov-report=
& $py -B -m coverage report --include='*/support_sets.py,*/support_spec_lexicon.py,*/evidence_groups.py,*/evidence_choice.py,*/evidence_exact.py,*/evidence_render.py,*/evidence_text.py,*/evidence_pack.py' --fail-under=80
& $py -m ruff check @files @new
& $py -m ruff format --check @files @new
& $py -m mypy --strict --follow-imports=silent @files @new
git diff --check -- @files
& $py -B -c "from tests.test_sets03_exact import matrix; print(matrix()['totals'])"
foreach ($n in 'SCOPE_REVISION','SUPPORT_STATE','RECHECK','EVIDENCE_SETS','SOURCE_SPAN') {
    Set-Item -Path "Env:DMSA_FEATURE_$n" -Value 0
}
$out = Join-Path $env:TEMP ('sets03-' + [guid]::NewGuid().ToString('N'))
foreach ($arm in 'core_01_05','core_03','full') {
    & $py -B -m benchmarks.memory_api.replay --suite dev --arm $arm --repeat 1 --out-dir "$out/$arm"
}
foreach ($seed in '1','42') {
    $env:PYTHONHASHSEED = $seed
    foreach ($arm in 'core_03','full') {
        & $py -B -m benchmarks.memory_api.replay --suite dev --arm $arm --repeat 1 --case cf-sets-complementary --case cf-sets-budget --case cf-sets-crowded-budget --out-dir "$out/$seed-$arm"
    }
}
```

在临时库、模拟适配器及本地确定性算法上完成。未读封存题，未接入真实模型。没有满足独立盲测和线上延迟门槛的证据，保持关闭。
