# 05 · 核心交付预算修复候选

2026-12-16。**隔离副本验证通过，未并入产品，不计入 M5 冻结验收。** 只交付 [budget.patch](budget.patch) 与本页。源码依据 M4 verified/snapshot.json，清单 SHA-256 为 d6d893409540887f7477f991df5a44d5634e19291104aad497c28a9c8c3164e9，与 m4-comparison.json 的 final 相同。复制时逐个核对 327 个 src 文件，实装后仅一个源码文件哈希发生变化。测试只复制所需原测试及依赖。参考知识库《方案落地与工程交付》，以冻结代码为准。

## 变更和边界

- 只改 coding/evidence_pack.py 的通用交付路径，新增 tests/test_core_join_budget.py。原来按每条分别扣减，缺少双换行，同时逐条向上取整不能代表合并后的 token。现在核心路径按原序试放完整条目，连来源头、说明及双换行统一调用 estimate_tokens，放不下则继续试下一条。
- 仅 01、05 均启用且未走 02、03、04 时做此交付核对。对实际入选行复用现有登记关系、完整组核验与 Delivery.revalidate，移除缺少前提的结论，不扩充权限或补入未选条目。03 仍从原分支提前返回。未改组合、补查、定位、schema、默认策略和公共接口。
- 候选会跳过核心路径中超额的整条，不沿用旧式局部截断。已选的独立行保留，移除失去前提的结论后不重新选取。该策略可能少返，尤其是长首条或多个候选争用预算时。额外核对已登记依赖有读时成本，未测生产时延。只处理已登记且能被现有规则解析的依赖。未实现跨行语义推断或组合优化。

## 实测

真实本地 TestClient Add/Search，临时 SQLite，无外部模型。用获准的两份公开脚本按 core_01_05 复放，热采样 0 次，脚本另做一次无拦截核对。三条完整来源依次为结论、政策、行程，单算共 680 字，双换行拼接后 684 字。

| 入口和限制 | 冻结版 | 补丁后 |
|---|---|---|
| HTTP exact 684 字、171 token | 684 / 171，三条 | 同序完整三条 |
| HTTP char_minus 683 / 171 | 684 / 171，超 1 字 | 207 / 52，仅完整政策 |
| HTTP token_minus 684 / 170 | 514 / 129，缺行程仍交结论 | 207 / 52，仅完整政策 |
| HTTP citation/1，top_k=2，宽预算 | 514 / 129，孤立结论 | 207 / 52，仅完整政策 |
| HTTP edge/slots，top_k=3 | 685 / 172，缺行程 | 378 / 95，政策及无关附件，孤立结论已移除 |
| HTTP citation/0，宽预算 | 855 / 214，四条 | 同序四条，仍含附件 |
| SDK 独立 token 反例，05 档 1 和 2 | 两条含头各 152、160 字，共 38+40 token，拼接后 79，额度 78 仍返两条 | 78 时仅原首条，79 时两条完整返回 |
| 模块显式拒绝行程，宽预算 | 结论与政策同时返回 | 只返回获准政策，不补行程 |

token_minus 原始失败属于缺前提，另造的两条 ASCII 样例才真正触发估算 token 超额。附件相关性在本次范围外。新增测试冻结版 6 失败、1 通过。开发中曾有局部变量同名错误，已在候选中修正。恢复原源码后重新跑最终测试，再移出新增测试并完整应用补丁。新增 7 项与原有 84 项合计 91 通过、0 失败。Ruff、格式、严格 mypy 两文件均通过，文件 300 和 84 行。pytest-asyncio 有事件循环弃用提醒。未跑全仓、其他 M5 数据或正式评分。

## 复现和校验

实际临时根为 C:\Users\MingTianbo\AppData\Local\Temp\iso05-eefd2ed3-cc47-41f4-bd81-b0ce6c0a1e01。已断言 dmsa.__file__ 和 evidence_pack.__file__ 均在此目录的 src 下，使用项目 .venv 的 Python 3.12。PowerShell 从 hermetic-dmsa 根目录开始，$copy 指向另一份包含原 src、pyproject.toml、tests 依赖的干净隔离副本。以下所有写操作只针对该副本。

```powershell
$patch=(Resolve-Path 'internal/development/2026-12-14-memory/plan-1215/m5/05/candidate/budget.patch').Path
$bin=(Resolve-Path .venv/Scripts).Path
Set-Location -LiteralPath $copy -ErrorAction Stop
$env:PYTHONPATH="$copy/src;$copy"
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:TEMP=$copy
$env:TMP=$copy
$n='tests/test_core_join_budget.py'
$e='src/dmsa/memory/coding/evidence_pack.py'
git apply --check $patch
git apply --include=$n $patch
& "$bin/python.exe" -B -m pytest -q -o addopts= -p no:cacheprovider $n
git apply -R --include=$n $patch
git apply --check $patch
git apply $patch
git apply --reverse --check $patch
& "$bin/python.exe" -B -c "import dmsa, dmsa.memory.coding.evidence_pack as ep; print(dmsa.__file__,ep.__file__)"
& "$bin/python.exe" -B -m pytest -q -o addopts= -p no:cacheprovider --tb=line $n tests/test_coding_memory_retrieval.py tests/test_sets_wiring.py tests/test_sets03_delivery.py tests/test_support_state.py tests/test_evidence_sets.py tests/test_m4_05.py
& "$bin/ruff.exe" check --no-cache $e $n
& "$bin/ruff.exe" format --check --no-cache $e $n
& "$bin/mypy.exe" --strict --cache-dir=nul --follow-imports=silent $e $n
```

工作树仅执行 git apply --check --whitespace=error，无实际应用。隔离副本正向应用和反向检查均成功。以下为 SHA-256，Windows 实装副本为 CRLF，另列 LF 形式便于跨平台复核。

| 文件 | SHA-256 |
|---|---|
| evidence_pack.py 原始 | 7e025064acf8458566b7e91213598b9bb8da9bcf90a3d656257815af2c8afde7 |
| evidence_pack.py 补丁后 | dfd87a2a325b2fa25c6176dfb5c9732f0de68c1178ca490457f40609b2a9b910 |
| evidence_pack.py 补丁后 LF | ed0d8521e7c866f242965718bd2b5cd554afccfa796673a72b1471f1d0ce8fe2 |
| 新增测试 | da0928a42c1ca954e308edaaea47587c81cbe8cead8dbf2f2805305de5370d0f |
| 新增测试 LF | 5ef668a532039145c37475864128fb034d6d487cd390b4b85726e0a6e450079a |
| budget.patch | 542bd7251e1cf2432db7624d02ee16d6866ce3fa0f7cc2807ff94b848f329959 |

无需迁移，冻结工作树无需回退。隔离副本回退可先 git apply -R --check 再 git apply -R 指向同一补丁。
