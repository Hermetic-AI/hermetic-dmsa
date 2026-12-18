# 04 有效期解析｜区间、截止日与日期回挂

**产品已锁定，可联测。** 一条通知写明周五当天结束，周五仍应可查，周六没有后续通知时应返回空。若后一条先写入、前一条后写入，也应按通知所载日期判断。

## 01 失败归因｜日期选择与上游可见性

- 纯函数起初每族各 5/10 对。旧解析只接受简单的两个日期连接形式，漏掉表示日终、启用与到期的谓词，以及 between 引出的区间。同时英文地点规则会把状态和日终短语里的介词误当地点线索。
- 只修复日期选择后，已见 B 轮纯函数两族各 10/10 对，全开 SDK 各 8/10 对。另有 5 侧在进入选择之前就已失去有效证据。逐层核对临时库内的原始行、授权后候选、闸门结果和实际交付，区分以下两处。
- 05 的 `gate_chunks(claims=False)` 对 2 侧在截止日丢掉全部行，01 的 `scope_gate` 未丢行。自述窗口始终使用右开端，没有处理明确包含末日的限定。现在只对紧接终点的明确包含说明把右端转换到次日。未说明、明确不含和无关的“含午餐”仍沿用原口径。
- 另外 3 侧的 01 范围断言在读闸门前仅剩最后写入的过期行。单独调用 `scope_gate` 已丢掉有效行，05 不叠加 01 时未丢。原因是逗号拆分后先保存了无时间限制的偏好断言，后面的生效、到期日期没附到它，结果被写入顺序覆盖。现仅将紧邻、完整、合法的日期后缀回挂到同句最后一条无起止日的断言，保留正文和坐标，不越过其他事项。

## 02 定向复核｜已见材料与自造回归

| 来源与路径 | 生效日 | 失效日 |
|---|---:|---:|
| B 已见纯函数，修复前 → 后 | 5/10 → 10/10 对 | 5/10 → 10/10 对 |
| B 已见全开 SDK，修复前 → 后 | 4/10 → 10/10 对 | 4/10 → 10/10 对 |
| B 已见全开 SDK，修复后逐侧 | 20/20 | 20/20 |
| A 已见纯函数及全开 SDK，分别统计 | 各 10/10 对 | 各 10/10 对 |

B 轮单侧 SDK 修复前为 9/20、14/20。过期侧空答必须确实为空，纯函数必须是空元组，不能把 None 当成拒答。有答案的侧要求唯一完整原行、必需组全在，且无禁用词。每侧各自建临时库，按原始顺序 Add，按原请求 Search。五个实验开关均为 1，未使用真实模型。只读已公开的 A、B 日期族 cases 和 gold，不运行裁判，不合并两条路径的分母。M5 的旧 boundary 另测纯函数 20/20 对，其他 440 个主查询中预筛触发 0。以上都不是 C 轮独立验收成绩。

首批区间反例修复前 15 失败、8 通过。后补末日和写入回归 7 项在底层修复前均失败。最终 `tests/test_final_04.py` 共 35 项，含倒序、闰日、跨年、显式排除、独立事件、事项冲突、跨用户、撤权和过期空档。连同 151 项原定向测试共 **186 通过、0 失败**，四个修改模块含分支覆盖率 97%。Ruff 检查与格式、严格 mypy 均通过。pytest-asyncio 提示默认事件循环范围将变化，mypy 提示 markdown 配置段未使用。

## 03 修改范围｜锁定文件与边界

| 文件（相对 src/dmsa/memory） | 行数 | 工作树字节 SHA-256 |
|---|---:|---|
| kernel/effective_focus.py | 236 | `843080b875bacf0580ac5209281f80f6c2b94f94457c5c0aebeadd2b5d0f1980` |
| kernel/effective_focus_dates.py | 244 | `e76c49dad2a4dfb848b5dcee18e87b0a2579e90ab375433cea7d86105d7a7880` |
| kernel/support_validity.py | 155 | `9db6256230fbd9f2113d73eede2ecadbf1fb9c08aa67741333f7a06d44b31b8e` |
| adapters/claim_sentences.py | 266 | `6ab60d095adcb8d86bb00149e0b729d9c431a86539ff5a6a47e15b2bd6287b0e` |

无 API、默认策略、权限、policy_gate、claim_patterns.py、评分或旧测试修改。没有数据库结构迁移。旧库中已写入的无期限断言不会自动补齐，需另行评估重建。未验证生产库、跨进程撤权、全文多事项复合区间或生产性能。最远可表示日期无法安全加一天，保留保守右开端。回退仅撤回该轮四处修改，保留协调方和此前改动。已写入的窗口不会因代码回退自动消失，隔离实验可直接丢弃临时库。

<details>
<summary>项目根目录 PowerShell 定向命令</summary>

```powershell
$py = '.venv/Scripts/python.exe'
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYTHONUTF8 = '1'
$work = Join-Path $env:TEMP ("final04-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $work | Out-Null
$env:TEMP = $work
$env:TMP = $work
$env:COVERAGE_FILE = "$work/cov"
$env:MYPY_CACHE_DIR = "$work/mypy"
$env:RUFF_CACHE_DIR = "$work/ruff"
$k = 'src/dmsa/memory/kernel'
$modules = @("$k/effective_focus.py","$k/effective_focus_dates.py","$k/support_validity.py","src/dmsa/memory/adapters/claim_sentences.py")
$new = 'tests/test_final_04.py'
$ts = @($new,'tests/test_repair_04.py','tests/test_followup_04.py','tests/test_validity_window.py','tests/test_claim_scope.py','tests/test_scope_local_updates.py','tests/test_scope_wiring.py','tests/test_scope_revision.py','tests/test_scope_store.py')
& $py -B -m ruff check @modules $new
& $py -B -m ruff format --check @modules $new
& $py -B -m mypy --strict @modules $new
& $py -B -m coverage run --branch -m pytest -o addopts= -p no:cacheprovider -q --tb=short @ts
& $py -B -m coverage report -m @modules
```

</details>
