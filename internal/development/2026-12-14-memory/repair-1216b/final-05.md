# 05 · C 轮受托决定交接

2026-12-16 10:46 锁定。修改 kernel/delegation_focus.py，新增 kernel/delegation_focus_choice.py 和 tests/test_final_05.py。保持 wants、decide 签名、公共协议和开关。参考知识库《方案落地与工程交付》，当前无 dmsa_coding_memory 工具。未改裁判、旧测试、日期提取或外部授权闸门，未接入模型。

## 接线和约束

沿用按时间排序的同域已授权原句。按问句事项建立独立委托周期，严格绑定委托人的本人表述、受托人及决策对象。新授权清空上次决定。建议、样本、他人和近名事项不作为决定。正常返回授权、对应决定两个 ID。撤回后不再采用代理人的选择，只有明确约定恢复且存在同一事项的保底原件，才返回撤回通知、保底两个 ID。缺任一必要项返回空元组。未识别目标的问句保留 None。共享层须同时交付整组，不能补回已过滤行。

两分句的撤回曾仅检查首句，丢失后半句的受托人，右侧沿用旧授权和决定。已改为同时核验完整通知，增加异名和正确受托人对照测试。协调方已反馈该已见单例再次通过。无证据需要改外部闸门。

## 实测

- 本轮纯模块初测 B 两类合计 0/40。初版 39/40，两分句修复后 40/40。mandate、rescission 各 10 对 20 侧。A 轮三类 60/60，M5 delegation 40/40。按同侧原句顺序输入 decide，核对必需项、范围及过期禁用项和限制词，B 要求两条原件。已见复跑不能替代新验收。
- 原有 31 + 30 项和新增 11 项共 72 通过、0 失败。两份本轮产品文件定向含分支覆盖率 93%。Ruff、格式和严格 mypy 通过。三份文件为 276、202、119 行。pytest-asyncio 提示事件循环默认值将调整。
- 未做整体 HTTP 联测、全仓门槛或新题评分。协调方负责上述复核和统一文档。

```powershell
$env:PYTHONPATH=(Resolve-Path src).Path
$env:PYTHONDONTWRITEBYTECODE='1'
$env:COVERAGE_FILE=Join-Path $env:TEMP ('del05c-'+[guid]::NewGuid())
$f=@('src/dmsa/memory/kernel/delegation_focus.py','src/dmsa/memory/kernel/delegation_focus_choice.py','tests/test_final_05.py')
.venv/Scripts/python.exe -B -m coverage run --branch -m pytest -q -o addopts= -p no:cacheprovider tests/test_repair_05.py tests/test_followup_05.py tests/test_final_05.py
.venv/Scripts/python.exe -B -m coverage report --fail-under=80 $f[0..1]
.venv/Scripts/ruff.exe check --no-cache @f
.venv/Scripts/ruff.exe format --check --no-cache @f
.venv/Scripts/mypy.exe --strict --cache-dir=nul --follow-imports=silent @f
```

## 限制与回退

只覆盖可从短句中识别的明确事项与单人委托。跨句代词、别名、多人共同决策、复杂条件、独立于事项之外的恢复规则和不完整历史没有完整保证。若原授权或撤销材料被上游省略，模块不能重建缺失事件。回退时仅移除入口对 choice 模块的调用和本轮新增文件，保留上一轮具名授权逻辑。无数据库迁移。
