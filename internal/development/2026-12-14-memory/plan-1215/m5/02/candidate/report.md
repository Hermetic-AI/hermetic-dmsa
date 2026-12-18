# 02 同号跨主题误配 · 隔离候选

2026-12-16。仅供后续联合回归的 [02-link.patch](02-link.patch)，不进入当前 M5 冻结验收。产品、既有验收材料和旧测试均保持原样。未提交、未切分支。参考知识库《RSI 与评测闭环》，保持相同输入并核对实际交付正文。

## 修复和边界

原逻辑校验编号、版本、授权和地域，但同号条款可以写明完全不同的业务主体。若指针没有数值，补回行还可能占用唯一名额。候选在既有授权、改写和范围检查之后，对带编号的中文数值条款检查首个数值前的主体。去掉编号、通用额度词和计量修饰，显式主体应出现在指针或问句中。只有编号或条款省略主体时保留正常命中。对同一编号通过检查的多份不同定义不按写入先后猜答案，保留原安全指针，重复相同文本不会触发多解。被拒项继续交给原排除集。没有扩大读取权限、增加查询或绕过装包，规则不包含样例编号、地区或金额。

补丁只改两个补查模块，共增加 31 行、删除 4 行，另新增 77 行测试。限制如下。

- 字面启发式仅处理本批补回的编号条款。不能覆盖首轮已召回的全部冲突、未读到的其他定义、同义改写、纯英文、数值在主体之前或跨句省略。措辞差异可能造成误拒，短文本不能证明主题唯一。相同金额的不同定义也可能保守拒绝。
- 默认宽度 240 的 region_both 仍只交付指针。正确国内条款首轮已在，零补查。此次不改首轮排序或装包。
- 仅开发用公开反例和原相关回归。未跑全仓、独立题、线上性能或其他候选联合测试。无官方分，不改变默认策略。

## 复现结果

| 公开输入 | 原版 | 打补丁后 |
|---|---|---|
| “南湾差旅额度详见修订 R8。”与“修订 R8：货场每月水费上限改为930元。”，问南湾差旅额度 | 货场水费 930 元 | 只留差旅指针 |
| 北岸差旅 R7 与同号仓库电费 | 误交 880 元 | 只留差旅指针 |
| R8 两份省略主语的上限，610 和 620 元，两种写入顺序 | 后写入的金额 | 均仅留指针 |
| R8 省略主语的 610 元与货场水费 930 元混排 | 一种顺序误交 930 元 | 两种顺序均交付 610 元 |
| 仅编号、带日期的更正、重复定义、完整住宿更正与合法短条款 | 正例可达 | 对应正例通过 |

- 同一新增测试文件，原版 **9 失败、9 通过**。其中默认宽度、无干扰、核心加 02 的进程内 HTTP Add/Search 6 失败、4 通过，强制首轮的模块测试 3 失败、5 通过。应用后分别 10/10 和 8/8。旧相关回归 124/124，合计 **142 通过、0 失败**。本机 Git 默认换行和保留 LF 两个副本结果一致，不重复计题。Ruff、格式、严格 mypy 通过，两个产品文件各 300 行，合计覆盖率 95%。
- 用 [公开 02 探针](../probe.py) 的副本在两侧独立空库重放 16 题。只运行 rule，核心 01+05 加 02，03/04 关闭，top_k=1，32 条干扰。原窄宽 15/16 → 16/16，宽度 240 为 14/16 → 15/16，两档均仅 wrong_subject 由错变对，实际多读 1 行、合法新增由 1 降为 0。正常 R7 和冬季例外均交付原文。来源、预算检查通过。这是同题复现，不并入冻结结果。
- 调试中首版误拒逗号分隔的通则，已统一处理指针中的逗号和空白并保留原断言。直接向 pytest-cov 指定两个深层模块曾触发 NumPy 重复导入，8 项收集错误。改为采集 dmsa 后按文件汇总，原测试全部执行。pytest-asyncio 有默认循环范围弃用提示。

## 校验和回退

在新建临时目录的 red、green 和 lf 副本内运行，核对 dmsa、tests、两个补查模块及公开探针的实际 __file__ 均位于各自副本。项目 .venv 提供 Python 3.12.11 和依赖。补丁经 git apply --check、实际应用及 git apply -R --check 验证。SHA-256 按原始字节计算，表内补丁后使用 LF。

| 文件 | M4 最终版 | 应用后 |
|---|---|---|
| src/dmsa/memory/kernel/recheck_signals.py | `f07974f4b3a8eed8ddecafa9d4e60edd6839801b5343dfdc90e1001114a87410` | `31d61992116ccf7b4ae1795ee8cbbf1ba6d68d1cf60809832062a122880a6389` |
| src/dmsa/memory/kernel/support_recheck.py | `c808198b64869a9b5794062249b9904b4e9f4ede1d15811bfa502a56d4f06938` | `15b4cfe535e2a540d34a71b623a22b089813d968f776afbf9dd250f0dad02c06` |
| tests/test_recheck_link_subject.py | 新增 | `40e9c01047a6ccabe92dc6497b6a9a6ddb35af04ab1a6a8959b42b0fc5391e82` |
| 327 个产品 Python 文件，沿用 M4 摘要算法 | `975ced550df7a18c621ccb47b75453df553f4b2ddfe236acefc5ff2f11b5bda4` | `0359fb4b13ad77b2401534992eccfc149120f5d5fc71f953c0e259fe41fafd6d` |

补丁 SHA-256 为 `a766ccc39cc37d972b20e896907674f164b9911f8c3e5bf41d5ed9c50b941b48`。本机 Git 默认应用改为 CRLF，集合摘要为 `2bafed42228ace1dd7d5793bf7e3e845e724cc97b4b7178f6b2d92258fc67b98`，三个变更文件转 LF 后逐个一致。无数据库或配置迁移。回退直接弃用隔离副本，或仅在已应用的隔离目录中确认反向检查通过后执行 `git -c core.autocrlf=false apply -R $patch`。

## 隔离复跑

在 hermetic-dmsa 下启动 PowerShell。命令创建新副本。先只装新增测试复现失败，再装两个产品文件。完整补丁的检查在装测试之前。

```powershell
$repo = (Get-Location).Path
$py = "$repo/.venv/Scripts/python.exe"
$dir = "$repo/internal/development/2026-12-14-memory/plan-1215/m5/02"
$patch = "$dir/candidate/02-link.patch"
$base = Join-Path $env:TEMP 'dmsa-m4-review-r4ls0uyp/verified'
$work = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ("isolated02-" + [guid]::NewGuid()))).FullName
$ErrorActionPreference = 'Stop'
Copy-Item -LiteralPath "$base/src" -Destination "$work/src" -Recurse
Copy-Item -LiteralPath "$repo/pyproject.toml","$dir/probe.py" -Destination $work
Set-Location -LiteralPath $work
New-Item -ItemType Directory tests | Out-Null
$old = 'tests/test_internal_recheck.py tests/test_recheck_lookup.py tests/test_recheck_wiring.py tests/test_recheck_02_budget.py tests/test_recheck_02_controls.py tests/test_m4_02.py tests/test_sets03_delivery.py tests/test_sets_wiring.py'.Split(' ')
$helpers = @('tests/__init__.py','tests/coding_memory_mcp_support.py','tests/support_state_support.py','tests/test_recheck_02_replay.py','tests/test_search_view_consistency.py')
foreach ($f in ($old + $helpers)) { Copy-Item -LiteralPath "$repo/$f" -Destination tests }
$env:PYTHONPATH = "$work/src;$work"
$env:PYTHONHASHSEED = '0'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:DMSA_RSI_MODELS = 'false'
$env:TEMP = $work
$env:TMP = $work
$env:COVERAGE_FILE = "$work/cov02"
$env:MYPY_CACHE_DIR = "$work/mypy"
$env:RUFF_NO_CACHE = 'true'
$new = 'tests/test_recheck_link_subject.py'
git -c core.autocrlf=false apply --check $patch
if ($LASTEXITCODE) { throw 'patch mismatch' }
git -c core.autocrlf=false apply --include='tests/*' $patch
& $py -B -m pytest -o addopts= -p no:cacheprovider -q --tb=short $new
git -c core.autocrlf=false apply --include='src/*' $patch
git -c core.autocrlf=false apply -R --check $patch
& $py -B -c 'import dmsa,tests,probe; from dmsa.memory.kernel import support_recheck,recheck_signals; from pathlib import Path; assert all(Path(m.__file__).resolve().is_relative_to(Path.cwd()) for m in (dmsa,tests,probe,support_recheck,recheck_signals))'
& $py -B -m pytest -o addopts= -p no:cacheprovider -q --tb=short $new @old --cov=dmsa --cov-report=
& $py -B -m coverage report --include='*/kernel/recheck_signals.py,*/kernel/support_recheck.py' --fail-under=80
$files = @('src/dmsa/memory/kernel/recheck_signals.py','src/dmsa/memory/kernel/support_recheck.py',$new)
& "$repo/.venv/Scripts/ruff.exe" check @files
& "$repo/.venv/Scripts/ruff.exe" format --check @files
& "$repo/.venv/Scripts/mypy.exe" --strict --follow-imports=silent @files
```

在上述临时目录内，应用产品改动前后各执行一次以下公开样例复核。

```powershell
@'
from probe import SCENARIOS, setup, audit
import sys
for default in (False, True):
    failures = []
    for case in SCENARIOS:
        with setup(case, 240 if default else case.width, "rule") as arm:
            result = audit(arm, case)
            assert result["source_ok"] and result["budget_ok"]
            if not result["pass"]:
                failures.append(case.name)
    sys.stdout.write(str((default, len(SCENARIOS), failures)) + "\n")
'@ | & $py -B -
```
