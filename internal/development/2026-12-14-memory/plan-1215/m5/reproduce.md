# M5 本地复算与重放

在 `hermetic-dmsa` 子仓内使用项目虚拟环境。先看[冻结与分工](plan.md)、[审定信息](approval.json)、[出题说明](new/README.md)和[盲审记录](blind-review.md)。本页的重放仅针对独立 240 对。交接题和借阅题已经完成单批使用，此处只引用[汇总](sealed/README.md)，不会再次读取。独立题本次运行后也属于已见题。

## 保留的版本

[两个输入快照](../../../../../benchmarks/results/m5-1216/versions.zip)共 743 项，含两份 snapshot.json。根目录为 M4 开工，verified 为 M4 最终。两者只打包 M4 快照清单指名的源码、公开回归题、评测模块和项目配置，不含真实库、交接题或借阅题。SHA-256 为 `250b5e1aa0ee51d0d853ecba1d4d5dfaf28c3a8be81ad277f72343ca03410592`。运行环境 Windows，Python 3.12.11。重新打包或换行转换会改变摘要。

```powershell
$env:PYTHONUTF8='1'
$env:PYTHONPATH=(Get-Location).Path+';'+(Resolve-Path src).Path
$env:PYTHONDONTWRITEBYTECODE='1'
$py=(Resolve-Path '.venv/Scripts/python.exe').Path
$m='internal/development/2026-12-14-memory/plan-1215/m5'
$e='benchmarks/results/m5-1216'
$t=Join-Path $env:TEMP ('audit-'+[guid]::NewGuid())
New-Item -ItemType Directory -Path $t | Out-Null
if ((Get-FileHash -LiteralPath "$e/versions.zip").Hash -ne '250b5e1aa0ee51d0d853ecba1d4d5dfaf28c3a8be81ad277f72343ca03410592') { throw 'hash mismatch' }
Expand-Archive -LiteralPath "$e/versions.zip" -DestinationPath "$t/input"
```

## 预演与正式重放

预演只用已见 V2 开发集前三题。正式流程按冻结的五个开关运行 15 组，包含 M4 开工时的全关组。每组在独立进程中使用同一份输入，每道题的每侧分别建立临时 SQLite，产品只收到题单的 Add/Search 输入。规范化组的顺序按 `scope_revision, recheck, evidence_sets, source_span, support_state`。所有组在每侧核对真实策略。热时延另测，不能将多个进程同时回放时的时延当作线上性能。

```powershell
$env:M5_SMOKE="$t/preflight"
& $py -B "$m/m5_run.py" $env:M5_SMOKE --smoke --base "$t/input" --workers 3
if ($LASTEXITCODE) { throw 'preflight failed' }
& $py -B -m pytest -o addopts= -q -p no:cacheprovider "$m/test_m5_audit.py"
if ($LASTEXITCODE) { throw 'self-test failed' }
& $py -B "$m/m5_run.py" "$t/fresh" --base "$t/input" --workers 4
if ($LASTEXITCODE) { throw 'replay failed' }
& $py -B "$m/m5_stats.py" "$t/fresh" "$t/fresh/summary.json"
if ($LASTEXITCODE) { throw 'recomputation failed' }
& $py -B "$m/trace_check.py" "$t/fresh" "$t/fresh/trace.json"
```

`m5_stats.py` 从落盘的原始记录重建每道题的判定和各组 27 项指标。摘要中 measures 每项依次是分子、分母和取值，分母为零时取值为空。对比项以名称中 vs 前者减后者为方向。每项 `per_family_wlt` 按胜、负、平排列。删族数组与 families 同序。按题族成对抽样 10000 次，取排序后第 250 和第 9750 个差值。题族只有 12 个，区间用于描述这批构造题的不确定性。

`trace_check.py` 另按同侧用户、仓库、请求、会话、消息编号及绝对字符区间核验实际返回正文。来源核实只能说明返回了哪条记录，不能证明它适合回答问题。

## 单项证据

[旧库](01/report.md) · [补查](02/report.md) · [组合](03/report.md) · [定位](04/report.md) · [状态](05/report.md) · [裁判](06/report.md) 分别保留复跑方法和统计范围。旧工具有的默认写本目录，重跑前把对应专项复制到隔离目录，保留原报告与日志。原专项检查可因识别出产品问题而返回非零。

## 原始记录与离线复算

[正式回放归档](../../../../../benchmarks/results/m5-1216/replay.zip) 含 manifest.json、15 份逐请求记录、15 份逐题报告和汇总，32 个文件已逐一回读核对。压缩包 SHA-256 为 `78c2a7c924e678b5afd5be7e3157bd4b001ad863d5e564617af12f9c3514e21d`。本机原仓库路径下，以下步骤只重算已保存的记录。换目录时先核对 inputs 中的两个摘要，再将解包副本 manifest.json 的 cases、gold 改为新绝对路径，清单文件自身摘要将随路径变动。请保留原归档。

```powershell
Expand-Archive -LiteralPath "$e/replay.zip" -DestinationPath "$t/recorded"
& $py -B "$m/m5_stats.py" "$t/recorded" "$t/recalculated.json"
& $py -B "$m/trace_check.py" "$t/recorded" "$t/verified-origins.json"
```

[重复核对](overlap.json)只对五批公开题比较归一化消息、问题、写入序列和成对事件。已封存的种子仅能从家族和顺序还原题号核对。未逐条核对封存题及借阅族的请求，也没有在不同题集间做语义相似度判定。

## 公开反例的联合修复候选

在当前子仓使用以下命令。候选验证需要原公开回归测试、配套 tools 文件和设计夹具，产品源码使用解包的快照。补丁只应用于新建的临时副本。静态检查和 61 个测试文件通过后，才在另一个隔离副本上使用 M4 公开输入做对照。未在这些补丁上运行本轮独立新题、交接题或借阅题。

```powershell
$patches = (Get-ChildItem -Path "$m/*/candidate/*.patch" -File).FullName
if ($patches.Count -ne 4) { throw 'expected four patches' }
& $py -B "$m/verify_candidates.py" --base "$t/input" "$t/joint" @patches
if ($LASTEXITCODE) { throw 'candidate tests failed' }
& $py -B "$m/candidate_public.py" "$t/joint" "$t/input"
```

[联合结果归档](../../../../../benchmarks/results/m5-1216/joint.zip)含四份补丁及合入后文件的摘要、测试清单、静态检查与 pytest 日志、24 个公开回归组的逐组差异。SHA-256 为 `fe4c361f23838f6b3a06295fa4b7dae8cfddf696b3ef4e8f39a570a791d4a149`。初次副本漏了公开 `proposal-fixtures.json`，导致 1 失败和 3 跳过，补齐后 924 项全通过。测试范围与 M4 大范围回归不同，未对候选运行全仓。
