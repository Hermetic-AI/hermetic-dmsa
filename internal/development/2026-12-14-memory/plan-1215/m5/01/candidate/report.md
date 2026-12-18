# M5 · 01 隔离候选 — 旧版清除后的来源绑定

**仅供后续评审，不进入冻结验收。** [clear.patch](clear.patch) 是相对 hermetic-dmsa 的统一差异。工作树产品与旧版均未修改。未改变 Add/Search、授权判断、默认策略、题目、旧测试或既有 M5 结果。没有提交。知识库未命中直接适用的清除迁移案例。当前环境未提供项目编码记忆 MCP。

## 现象与修复条件

在 M4 最终版给 a 写入请求 r，正文 Nira lives in Nice.，得到版本 1。M4 开工版删除 a，原文和请求消失，代次推进到 2，但旧程序不认识 source_bindings。最终版重开后，用 r 写入 Nira lives in Delft.，消息 ID 与旧 ID 相同，触发 CodingMemoryError，底层为 UNIQUE constraint failed: source_bindings.user_id, source_bindings.message_id。

候选在 coding/schema.py 增加导入和一次 SQL 拼接，SQL 位于新增的 coding/schema_binding_cleanup.py。执行点在现有 BEGIN IMMEDIATE 建表及历史回填之后、COMMIT 之前。不新增表、索引或永久触发器。每次开库重查，允许旧程序日后再次清除。不在 Add 冲突时覆盖绑定。

只有以下条件全部成立才删除对应绑定。

- 同一 user_id（含原作用域分区）的 scope_epochs.epoch 为整数，严格大于绑定的正整数 revision。
- 同一分区没有 corpus、requests、messages、chunks、scope_claims、temporal_facts 行。
- 数据库内不存在该 message_id 对应原件。

这是一组从旧版 delete_scope 行为推导出的保守条件。没有专门的清除墓碑，无法区分完全模拟出同样空分区和代次的异常数据损坏。仅缺原件、仅代次增加、已重建活跃分区或代次异常一律不修。旧版清除后若已换请求 ID 写入新内容，仍需另外核对，不可直接清空该分区。没有扩大读取权限，未删除或改写原件、历史决定、其他用户的有效绑定或清除代次。

## 独立验证

使用 Windows、项目 .venv Python 3.12，临时 SQLite。旧清除进程从 %TEMP%/dmsa-m4-review-r4ls0uyp/src 导入，新进程从 verified/src 的隔离副本导入。最终验证在第二份干净副本先跑新增测试，再移出临时新增测试，执行 git apply --check、git apply、git apply -R --check，最后跑测试。原工作树只执行 git apply --check，已通过。四阶段各启动一个独立解释器，显式 PYTHONPATH，打印 schema.__file__ 并断言所有已加载 dmsa.* 文件均在指定 src 内。

| 独立检查 | 原产品 | 应用交付补丁后 |
|---|---|---|
| 新增 tests/test_binding_clear_upgrade.py | 9 通过、2 失败。重用 ID 冲突，开库无清理故障触发 | 11 通过、0 失败 |
| 四个既有测试文件 | 未另计原版 | 50 通过、0 失败，连新增共 61/61 |
| 真实新写 → 旧清 → 新重开重试 → 新重启 | 前两步各 8/8，第三步第一组即报唯一键冲突，停止。未将其余 7 组计为本次原版失败 | 8 个独立库全部完成四阶段，8/8 |
| 静态检查 | — | Ruff 与严格 mypy 均通过，涉及 3 文件，分别 298、20、116 行 |

真实往返使用原专项顺序的五开关位 scope_revision、support_state、recheck、evidence_sets、source_span，取 00000、10000、01000、11000、11100、11010、11001、11111，dense_weight=0。各库另给 b 写同号 r 的 Lima 和第二版 Paris。旧版清除 a 后确认残留 1 行，候选重开先查空，再对 r 写 Delft 并重试，两次返回 3。再启查询仅 Delft，a 的历史版本 1 为空，b 的版本 1 仍为 Lima，代次 a=3、b=2，总绑定数 3。真实往返为手工隔离实验，补丁内自动化测试通过保留旧绑定模拟相同数据库状态，不依赖本机旧源码路径。

负例覆盖缺失、相等、倒挂、非整数代次，分区已重新写入，仍有 corpus、请求、原件或分片。另对两个可清理分区注入第二次删除前 RAISE(FAIL)，确认开库失败且两条绑定和两处分区代次原样保留。解除临时故障后可重新开库和写入。故障钩子仅在测试临时库。未测试并发升级、大库开库成本、生产数据、其他历史版本或全仓。旧版读长文缺限定、缺少绑定的旧数据召回及原专项其他问题均不在补丁范围。

## 复跑

从 hermetic-dmsa 执行以下 PowerShell，仅对新建临时副本应用。依赖项目虚拟环境和指定 M4 快照。若快照或原测试有漂移，请先停止并核对。原版失败可通过只复制新增测试到未改动副本并运行该文件复现。下方是补丁后回归。

```powershell
$base=(Get-Location).Path
$patch=(Resolve-Path 'internal/development/2026-12-14-memory/plan-1215/m5/01/candidate/clear.patch').Path
$old=Join-Path $env:TEMP 'dmsa-m4-review-r4ls0uyp'
$t=New-Item -ItemType Directory -Path (Join-Path $env:TEMP ('m501-'+[guid]::NewGuid()))
Copy-Item "$old/verified/src" "$t/src" -Recurse
Copy-Item pyproject.toml "$t/"
New-Item -ItemType Directory "$t/tests" | Out-Null
foreach($n in '__init__','conftest','test_m4_05','test_joint_01_05','support_state_support','test_recheck_02_replay','test_recheck_wiring','test_search_view_consistency','coding_memory_mcp_support','test_scope_store','test_scope_revision'){
    Copy-Item "tests/$n.py" "$t/tests/"
}
Set-Location $t
$env:PYTHONPATH="$t/src"
$env:MYPYPATH=$env:PYTHONPATH
$env:COVERAGE_FILE="$t/.coverage"
$env:TEMP=$t.FullName
$env:TMP=$t.FullName
$py="$base/.venv/Scripts/python.exe"
git apply --check $patch
if($LASTEXITCODE -ne 0){throw 'check failed'}
git apply $patch
if($LASTEXITCODE -ne 0){throw 'apply failed'}
git apply -R --check $patch
& $py -B -c "from dmsa.memory.coding import schema; print(schema.__file__)"
& $py -B -m pytest -o addopts="" -p no:cacheprovider -q --tb=short tests/test_binding_clear_upgrade.py tests/test_m4_05.py tests/test_joint_01_05.py tests/test_scope_store.py tests/test_scope_revision.py
$f=@('src/dmsa/memory/coding/schema.py','src/dmsa/memory/coding/schema_binding_cleanup.py','tests/test_binding_clear_upgrade.py')
& "$base/.venv/Scripts/ruff.exe" check --no-cache $f
& "$base/.venv/Scripts/mypy.exe" --strict --follow-imports=silent --cache-dir="$t/mypy" $f
```

## SHA-256 与回退

产品摘要沿用 M4 的 src/**/*.py 相对路径排序及文件原字节摘要算法。临时目录 Git core.autocrlf=true，应用后 3 文件为 CRLF，逐个统一换行比较与作者副本一致。

| 对象 | SHA-256 |
|---|---|
| M4 最终版 327 文件 | 975ced550df7a18c621ccb47b75453df553f4b2ddfe236acefc5ff2f11b5bda4 |
| 候选作者副本 328 文件 | fbcbd65554ea43b087964a943c3fb61cf04dbb1b5a7aa93d19180ee26ab752d1 |
| 实际应用后 328 文件 | 6320f3c5471222068156575b1c1096445094658c693718f8deeec9f57ad55355 |
| schema.py 原始 | 49b01d1fbe5b6d3a68c5130e7a3144026e03bd6f2c5d7e9ab8e5ac9b3418711f |
| schema.py 应用后 | 6a086fa7fe51630bca2f8cbb09db27deb7b3ce7a455f5a7d143e808886fe8f25 |
| schema_binding_cleanup.py 应用后 | a5e04b00081b56e8b96037a7d6dbf1a6bf6819b2c94e867f067044efa606f722 |
| test_binding_clear_upgrade.py 应用后 | a1b0b1c964e97fc8a3dd073d82d3f2ab14110df59ac373fd4515f8d7f539aec6 |
| clear.patch | 376f053fb7efe726ce39f5c4dde47801c8e358bc02a91d750ebd10e34926378a |

只在测试副本执行 git apply -R --check 后再 git apply -R 即可撤销代码。回退代码不能还原已提交的清除操作，也不应补回失效绑定或还原删除前数据库。保留现有代次和授权状态，停用旧写入端。此候选不构成降级支持或发布许可。
