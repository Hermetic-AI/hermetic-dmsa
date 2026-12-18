# 05 · B 轮具名授权交接

2026-12-16 10:31。已锁定 kernel/delegation_focus.py、kernel/delegation_focus_named.py。仅新增 tests/test_followup_05.py，未改原测试。参考知识库《方案落地与工程交付》，项目编码记忆工具未提供。未接触未公开题、他人临时库、模型或封存材料。

## 共享约定

保留 wants 与 decide 签名。输入沿用授权、用户、仓库、版本和时间过滤后的有序原句。带日期或时效意图的问句返回 False / None，由 04 接管。按原回归约定，普通问句仅带 day 参数仍可识别。

- 具名授权匹配授予人、受托人、动作和场所。查获授权人仅给有效正例。查最新决定可返回对应撤销原件，不能同时交付旧正例。
- 转委托要求两条有向授权、中介相同、三人互异、动作相符，且上游明确允许转授。下游范围必须在上游许可范围内。按上游、下游顺序返回两个行键，请共享层同时交付或同时拒绝，复查权限与预算。
- 多解、缺环或明确撤回返回空元组，未接管返回 None。不同场所决定分别生效。若一条多场所原件已有部分失效，不以整条原件证明剩余授权。
- 本模块只提取原件，不能替代真实访问控制。授权撤销消息必须在输入中可见。省略主体、条件授权、别名、复杂长句、跨行指代、多跳以及多词人名未完整覆盖。日期分流依据问句表达，依赖共享层判定优先级。

## 定向验证

首次收集遇到并行开发中 04 依赖 effective_focus_scope 暂缺。该文件就绪后按正常包导入复跑，不修改其他模块。原 31 项和新增 30 项共 61 通过，0 失败。两份产品文件含分支覆盖率合计 93%。Ruff 与严格 mypy 均通过。文件长度分别为 271、230、179 行。

```powershell
$env:PYTHONPATH=(Resolve-Path src).Path
$env:PYTHONDONTWRITEBYTECODE='1'
$env:COVERAGE_FILE=Join-Path $env:TEMP ('del05b-'+[guid]::NewGuid())
$f=@('src/dmsa/memory/kernel/delegation_focus.py','src/dmsa/memory/kernel/delegation_focus_named.py','tests/test_followup_05.py')
.venv/Scripts/python.exe -B -m coverage run --branch -m pytest -q -o addopts= -p no:cacheprovider --tb=short tests/test_repair_05.py tests/test_followup_05.py
.venv/Scripts/python.exe -B -m coverage report --fail-under=80 $f[0..1]
.venv/Scripts/ruff.exe check --no-cache @f
.venv/Scripts/mypy.exe --strict --cache-dir=nul --follow-imports=silent @f
```

已见样本按原始写入顺序生成行键，直接调用纯函数，核对所选原文必需项、限定和禁用项。A 轮 grant_actor、relay_scope、withdrawal 各 10 对 20 侧，合计 60/60。M5 旧 delegation 20 对 40/40，原件顺序仍为指派在前。以上仅是已见输入的模块检查，未经过 HTTP 或正式裁判，未验证全新题。协调方负责联测、评测和算法文档。无迁移。回退只需恢复上一版 delegation_focus.py 并移除本轮新增模块及专属测试。
