# 01 修订链判定｜B 轮交接

产品已锁定，未提交。仅改 src/dmsa/memory/kernel 下 revision_focus.py、revision_focus_terms.py，新增 revision_focus_language.py 和 tests/test_followup_01.py。未改接口、开关、共享入口、旧测试或评测数据。参考知识库《数字记忆与Agent架构·决策记录》的检索与评测分层思路。

## 问题与处理

A 轮归档两类修订合计 0/20 对。旧模块对带修饰词的主体、属性前置的查找请求和多次修订可能返回 None，常规检索仍可能带回过时值。

- wants 识别中英文查找请求。按所属关系归一属性语序，保留主体限定词和英文姓名尾部，避免混淆其他主体或同主体相邻字段。
- decide 只在传入的可见行内判断。先看明确生效日。无日期且同主题有多次修订时，要求普通更新、后续更新、最终确认的阶段严格递进，允许跳级。不同主题不参与递进。多个普通陈述、同阶段冲突、逆序、混合日期或相关特殊条件等回退 None，不凭行号定胜负。
- 调用方仍需按权限、原闸门和 known_at_revision 截断。接口无逐行版本号，无法判断两行是否同批写入。明确递进依赖原文信号，重复同阶段即使来自不同版本也不强行合并。None 表示常规检索继续，不能保证其最终输出。

## 定向实测

- 86 通过，0 失败。新增 25，原修订单测 47，原闸门 14。三份产品文件分支计入覆盖率合计 92%。四文件 Ruff、格式检查及严格 mypy 通过。未使用真实模型。
- 公开 A 轮旧题只读复查。每侧按 known_at_revision 截取 adds，用每条首消息原文模拟 rows，传 valid_at。核对返回文本命中每组 required，且无 forbidden_current、forbidden_scoped、forbidden_foreign。revision_tail 和 revision_middle 各 10/10 对，各当前 20/20、历史 20/20，共 80/80 次。其余 200 次均返回 None。
- M5 已见 revision 按可见前缀预期行核对 80/80，右侧主查询倒序和单行各 20/20。其余 480 次中预筛命中 74 次，实际接管 0 次。
- 以上为纯函数诊断，不能与归档端到端成绩直接比较。未跑新题、全仓、HTTP 联合验收或性能评测，协调方统一复核。

## 复跑

在 hermetic-dmsa 根目录用 PowerShell 执行。

```powershell
$env:PYTHONPATH=(Resolve-Path src).Path
$env:PYTHONDONTWRITEBYTECODE=1
$k='src/dmsa/memory/kernel'
$files=@((Get-ChildItem $k/revision_focus*.py).FullName)+@('tests/test_followup_01.py'); $env:COVERAGE_FILE=Join-Path $env:TEMP ("revb01-"+[guid]::NewGuid())
.venv/Scripts/ruff check --no-cache $files
.venv/Scripts/ruff format --check --no-cache $files
.venv/Scripts/mypy --strict --follow-imports=silent --cache-dir=nul $files
.venv/Scripts/python.exe -B -m coverage run --branch -m pytest -o addopts="" -p no:cacheprovider -q --tb=short tests/test_followup_01.py tests/test_repair_01.py tests/test_repair_01_gate.py
.venv/Scripts/python.exe -B -m coverage report --fail-under=80 $files[0..2]
```

回退时按协调方保存的 A 版快照恢复 revision_focus.py 和 revision_focus_terms.py，再移除新增的 revision_focus_language.py。当前这些文件在 Git 中未跟踪，不能依赖 git restore。无需迁移数据库。
