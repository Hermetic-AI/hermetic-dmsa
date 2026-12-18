# 04 隔离候选 · 英文年份和 EUR 报价

[eur.patch](eur.patch) 的路径相对 hermetic-dmsa。**只在新建临时副本中应用，未纳入 M5 冻结验收。** 工作树产品及旧测试未改动，[专项报告](../report.md) 的两次英文失败和未过门槛的判断保持原样。

## 改动与复现

只给 `src/dmsa/memory/kernel/span_boundaries.py` 增加 18 行，另建 `tests/test_span_04_eur.py` 88 行。修复后产品模块 213 行。未改授权、来源绑定、检索入口、策略或原文。

`Oslo night allowance 2025 EUR 85` 原先提取到多余的金额 `2025eur`，目标句 `The 2025 Oslo night allowance is EUR 85.` 缺该字段，导致多片没有锚点。候选只在提取匹配字段时，把前置 EUR 和后面的价格绑定，得到 `2025`、`85`、`eur`、`85eur`。保留真实的 `2025 EUR`。年份与金额都为 2025 时，还须证实独立年份，防止同一金额充当两项依据。

真实临时库 Add/Search，核心 01+05 加 04，02、03 关，top_k 为 1，预算 4096 字符、3200 估计 token。旧年金额 60 与目标同原件。未加载真实模型。反例来自已公开专项和自造负例。

| 原件与切片 | M4 原产品 | 隔离应用后 |
|---|---|---|
| 1710 字，420/48，5 片 | 空 | [393,508) |
| 2900 字，1800/160，2 片 | 空 | [1991,2106) |

两条均逐字等于原件的 115 字正文，包含 Northern branch 标题、仅正式员工、2025 年 85 欧元和培训期间除外。每条分别查错年同价、同年旧价、850、USD，8 次均为空。

- 最终新增测试先在未改产品的副本跑，7 失败、3 通过。两项双接口都收到空列表。开发候选第一版还出现同值年份误判、金额后跟晚数误判，补了约束后新测试 10/10，含两项双接口和八项模块测试。覆盖前后置真实四位价格、小数价格、同句混价、同值年份与百分数。
- 另取干净副本应用完整补丁，相关旧测试 162/162，总计 **172 通过、0 失败**。包括 M4 北京三片、限定条件、预算少一、失权、版本、摘要和重叠损坏。旧测试副本逐字一致。Windows 默认换行和强制 LF 各验证一次，未累加次数。
- 工作树根目录仅做 `git apply --check`，通过。临时副本正向检查、实际应用和反向检查均通过。Ruff 检查与格式、严格 mypy 在修改模块和新测试上通过。pytest-asyncio 有默认事件循环范围弃用警告，mypy 提示 markdown 配置段未使用。
- 在 clean、verify、lf 三个副本中核查 `dmsa`、`span_boundaries`、`support_locate`、新测试的 `__file__`，均位于对应副本。实际 LF 导入为 `…/isolated-45687365-8d0b-42ce-a424-00d1dee3077c/lf/src/dmsa/memory/kernel/span_boundaries.py`。

## SHA-256

| 对象 | 摘要 |
|---|---|
| M4 产品 327 个 Python 文件 | `975ced550df7a18c621ccb47b75453df553f4b2ddfe236acefc5ff2f11b5bda4` |
| 应用后同集，LF | `01951a3aba09f2b5d26f3097bc970999d3bae87d220d23927c635dee06c69468` |
| span_boundaries.py 原始 | `746a8848a6f57eab68539f8af41403c79cde356091684382beb63ba30af23329` |
| span_boundaries.py 应用后，LF | `cf3c51e7c3c84a11682da604ffeaa8ec6bdbb0b9f9cc61274eea3c29c6e40067` |
| 新测试，LF | `818588106842297662e00e6227307ff419edf171e0f648f114ff1c3d98b8e048` |
| eur.patch | `b017a6bc5b15119422c4b54cd19fca5917c73dca76d374386b429225dca0db33` |

集合按仓库相对路径升序，每行拼接文件字节 SHA-256、两个空格、正斜杠路径和 LF，再对 UTF-8 求 SHA-256。Windows 默认 Git 应用后两个文件转为 CRLF，产品模块字节摘要为 `65ac6317f67d38080d7dd3f9661aeabcab2b19d309fd7dc30a9efc770232d685`，归一到 LF 后和上表一致。

## 隔离复跑

从项目根目录执行以下 PowerShell 等价步骤。先在新目录只应用测试以观察失败，然后补产品模块。使用项目 .venv，所有写入在新临时目录。

```powershell
$py = (Resolve-Path .venv/Scripts/python.exe).Path
$patch = (Resolve-Path 'internal/development/2026-12-14-memory/plan-1215/m5/04/candidate/eur.patch').Path
$mod = 'src/dmsa/memory/kernel/span_boundaries.py'
$test = 'tests/test_span_04_eur.py'
$old = @('tests/test_source_span.py','tests/test_span_integration.py','tests/test_span_symbols_budget.py','tests/test_span_wiring.py','tests/test_span_04_locate.py','tests/test_span_04_choices.py','tests/test_m4_04.py')
$root = Join-Path $env:TEMP ("eur04-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path "$root/copy/tests" -ErrorAction Stop | Out-Null
New-Item -ItemType Directory -Path "$root/copy/src" -ErrorAction Stop | Out-Null
$env:TMP = $root
$env:TEMP = $root
$env:RUFF_CACHE_DIR = "$root/ruff"
$env:MYPY_CACHE_DIR = "$root/mypy"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$env:PYTHONHASHSEED = '0'
Copy-Item -LiteralPath pyproject.toml -Destination "$root/copy"
Copy-Item -LiteralPath ($old + @('tests/__init__.py','tests/conftest.py','tests/support_state_support.py')) -Destination "$root/copy/tests"
& $py -B -c "from pathlib import Path; import shutil; shutil.copytree('src/dmsa',Path(r'$root')/'copy/src/dmsa',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))"
Set-Location -LiteralPath "$root/copy" -ErrorAction Stop
$env:PYTHONPATH = (Resolve-Path src).Path
git -c core.autocrlf=false apply --check --whitespace=error-all $patch
git -c core.autocrlf=false apply --include=$test $patch
& $py -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short $test
git -c core.autocrlf=false apply --include=$mod $patch
& $py -B -c "from pathlib import Path; from dmsa.memory.kernel import span_boundaries as m; assert Path(m.__file__).resolve() == Path('$mod').resolve()"
& $py -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short $test @old
& $py -B -m ruff check $mod $test
& $py -B -m ruff format --check $mod $test
& $py -B -m mypy --strict $mod $test
git -c core.autocrlf=false apply --reverse --check $patch
```

## 限制与回退

这次只处理空格或制表符分隔的 EUR 报价。紧邻价格的裸年份限 1900 至 2099，避免把所有四位数都当年份。对紧随其后的百分号、日数、晚数和小时数保留原解析。复杂数量、千分位、其他币种和自然语言歧义未穷举。单片缺锚点时仍可按原策略整片回退，不能把多片错年错价拒答推广到全部 Search。未跑全仓、正式评测或性能验收。

无数据迁移。候选没有进入工作树，无需产品回退。若要撤销临时副本内的应用，在该副本内先反向检查，再运行 `git -c core.autocrlf=false apply --reverse $patch` 即可。
