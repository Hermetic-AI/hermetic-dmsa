# 04 生效日期选择｜到期当日与授权交接

**产品代码已锁定，可供协调方合测。** 沿用 `wants(query, *, day=None)` 和 `decide(query, rows, *, day=None)`，不改共享接线、默认开关或公共协议。仅在原有分支内处理已授权完整短行，原文及其限定不裁切。协调方负责整体回归、评测和算法文档。

## 01 原因与处理｜同一事项的交接

例如，旧人负责到 2 月 29 日（含当天），新人 3 月 1 日才接任。提前一天用新人、把旧人的另一项业务拿来补位，都会给出错误的授权依据。复现发现有三处问题。

- 句尾独立生效日期字段没有进入候选，故两条新记录生效当天仍返回旧值。现在解析前后置日期、独立日期标签和明确的交接词。出现在日期前的独立标签只允许回看同一行紧邻的一句。
- 原先遗漏中文有效期终点，还会把人名与“获”“授权”等相邻字拼成额外匹配词，导致有效的旧记录输给尚未开始的接替记录。现在分开处理起止方向和包含性，明确“不含”优先于默认闭区间，英文 until 仍默认不含，明确 inclusive 时包含。
- 仅按词重合难以区分同一授权人办理不同事项、同一事项来自不同授权人、同一主题在不同期次的记录。独立核对期次、授权人和动作对象，兼顾英文被动语态与接任动作词形。相关记录只有明确对象冲突时返回空元组，证据不足时沿用原有回退。

## 02 定向验证｜仅限已见输入与自造反例

A 轮已归档的两个日期族各 10 对。每侧单独建临时 SQLite 库，按原顺序写入并原样传递显式 valid_at。真实 SDK 使用五个开关均为 1 的策略。每侧要求只交付一条，与输入中的整条原文逐字相等，覆盖所有必需组且不含所列禁用词。两侧都对才计一对。此处只做本地回归，未运行官方裁判。

| A 已见题族 | 纯函数修改前 → 后 | 全开 Add/Search 修改前 → 后 | 全开正确侧数 |
|---|---|---|---|
| effective_day | 8/10 → 10/10 | 8/10 → 10/10 | 18/20 → 20/20 |
| expiry_day | 5/10 → 10/10 | 5/10 → 10/10 | 15/20 → 20/20 |

- 两种路径修复前均为 2 侧取旧值、5 侧空答。修复后两种路径均逐侧完整，未将路径次数相加。M5 旧 boundary 另做纯模块回放，20/20 对、40/40 侧通过，其他 440 个主查询均未触发预筛。
- 新增自造用例首批在原实现上 18 失败、5 通过。扩充反例时又发现被动交接、区间终点明示排除、单次办理日期外推这三种失败。最终独立测试 33 项通过，原定向测试 38 项通过，合计 71 项无失败，三模块含分支覆盖率 98%。Ruff 检查和格式、严格 mypy 均通过。pytest-asyncio 有默认循环范围弃用提示，mypy 提示 markdown 配置段未使用。
- 未查阅下一轮独立输入、其他方向临时库或任何交接封存材料。没有使用外部模型。此结果不构成新一轮独立验收，不推断整组分数、HTTP 行为或生产性能。

## 03 交接边界｜限制和回退

日期必须明确到日。词形比较面向常见短句，无法穷举跨语言同义改写、长复合姓名、多层转委托、指代、省略授权主体及多事项混写。输入必须由共享入口先完成用户、仓库、历史坐标与权限核验。日期选择只决定返回哪些现有行，不能授予权限。无迁移，回退时恢复本轮前两个模块的对应内容并去掉新增的 scope 辅助引用，不回退其他方向的未提交改动。

| 文件 | 行数 | 锁定 SHA-256 |
|---|---:|---|
| effective_focus.py | 250 | `74e54e89eea38b6e27a8b6487c995879c9c67e9c522791310be111f9cfb88d22` |
| effective_focus_dates.py | 184 | `d1a95cfc94f1c0b104b18dab98813a64924cf6ef187b8cac3fe7e92658ca64ad` |
| effective_focus_scope.py | 158 | `40a72f736e43ce7129d9970a7d5ed241c8f312ce1ee73ebe1b69ef89e40f8da0` |

<details>
<summary>项目根目录 PowerShell 定向复跑</summary>

```powershell
$py = '.venv/Scripts/python.exe'
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYTHONUTF8 = '1'
$work = Join-Path $env:TEMP ("follow04-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $work | Out-Null
$env:TEMP = $work
$env:TMP = $work
$env:COVERAGE_FILE = "$work/cov"
$env:MYPY_CACHE_DIR = "$work/mypy"
$env:RUFF_CACHE_DIR = "$work/ruff"
$kernel = 'src/dmsa/memory/kernel'
$modules = @("$kernel/effective_focus.py","$kernel/effective_focus_dates.py","$kernel/effective_focus_scope.py")
$test = 'tests/test_followup_04.py'
& $py -B -m ruff check @modules $test
& $py -B -m ruff format --check @modules $test
& $py -B -m mypy --strict @modules $test
& $py -B -m coverage run --branch -m pytest -o addopts= -p no:cacheprovider -q $test tests/test_repair_04.py
& $py -B -m coverage report -m @modules
```

旧 M5 纯模块复核方法见 [04 首轮交接](04.md)。A 轮仅取 `fresh/cases.jsonl`、`fresh/gold.jsonl` 中上表两族，逐侧取唯一请求，按同一 case_id、侧别和 probe_id 对齐。全开使用项目 `CodingMemory` 直接 add 和 search，五个开关为 scope_revision、support_state、source_span、evidence_sets、recheck。

</details>
