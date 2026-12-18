# 01 修订语句解析｜C 轮交接

已锁定产品，未提交。参考知识库《数字记忆与Agent架构·项目总览》的历史回放经验，按可见版本分别核对当前和历史。当前工具没有 dmsa_coding_memory 接口，未检索或写入该服务。

## 复现与改动

B 轮归档 replacement、snapshot 各 0/10 对。修复前以已公开原文直接调用 decide，两类各 40 次均未命中。版本说明、输出指令会触发多句或条件预筛，部分事实又把属性放在值之后或将更正和新值分在两个分句。

- 修改 src/dmsa/memory/kernel/revision_focus.py。预筛与判定使用同一查询清理函数。对证据先检查限制、日期和多句，再解析语序，仍有未知逗号分句则放弃判定。
- 新增同目录 revision_focus_clauses.py。将无具体版号的查询状语、输出指令与主题分开，识别中英文所属、选择、登记、倒装、即时更正及明确终态。只归一内部匹配文本，返回原始行 ID。
- 修改同目录 revision_focus_terms.py。初次把“用”当普通谓词导致 M5 退化到 77/80，现仅在缺少其他谓词且“用”前完整主题一致时识别，恢复 80/80。
- 新增 tests/test_final_01.py，覆盖可见前缀、相邻字段、异主体、单行、条件、未知分句与同级冲突。未改旧测试、共享接线、公共 API、默认开关或判题。

## 定向验证

新测 18、原回归 86，共 104 通过，0 失败。四个产品模块合计覆盖率 93%（含分支）。五文件 Ruff 检查、格式核验与严格 mypy 通过，最长 237 行。无真实模型，覆盖率文件单独存放在临时目录。

| 公开旧题 | 纯函数检查 | 其他族实际接管 |
| --- | --- | --- |
| B replacement、snapshot | 各 10/10 对，各当前 20/20、历史 20/20 | 0/200 |
| A revision_tail、revision_middle | 各 10/10 对，各当前 20/20、历史 20/20 | 0/200 |
| M5 revision | 80/80，另右侧主查询倒序和单行各 20/20 | 0/480，预筛命中 96 |

旧题诊断对每侧 adds 按 known_at_revision 截取前缀，取首条消息构造有序 rows，传入 valid_at。A、B 对照每组 required 及三类 forbidden，M5 核对该批已知预期行。仅验证选择器，未模拟授权、闸门实际丢行、分块、指令拼接或 HTTP。不能用旧题纯函数结果推算 C 轮独立验收。

## 复跑与边界

在 hermetic-dmsa 根目录运行以下 PowerShell 命令。

```powershell
$env:PYTHONPATH=(Resolve-Path src).Path
$env:PYTHONDONTWRITEBYTECODE=1
$k='src/dmsa/memory/kernel'
$files=@((Get-ChildItem $k/revision_focus*.py).FullName)+@('tests/test_final_01.py'); $env:COVERAGE_FILE=Join-Path $env:TEMP ("revb01-"+[guid]::NewGuid())
.venv/Scripts/ruff check --no-cache $files
.venv/Scripts/ruff format --check --no-cache $files
.venv/Scripts/mypy --strict --follow-imports=silent --cache-dir=nul $files
.venv/Scripts/python.exe -B -m coverage run --branch -m pytest -o addopts="" -p no:cacheprovider -q --tb=short tests/test_final_01.py tests/test_followup_01.py tests/test_repair_01.py tests/test_repair_01_gate.py
.venv/Scripts/python.exe -B -m coverage report --fail-under=80 $files[0..3]
```

历史上界仍依赖调用方，模块无法得知每行的原始版本。规则只处理有明确结构的短句，不保证识别任意省略、跨句指代或同义表达。同阶段多修订冲突不按顺序取最后一行，返回 None 后由常规链路处理。整体联测与公开文档由协调方负责。

如需回退，从 B 轮源码快照恢复 revision_focus.py、revision_focus_terms.py，移除新增的 revision_focus_clauses.py 并停用对应新增单测。无需迁移数据。
