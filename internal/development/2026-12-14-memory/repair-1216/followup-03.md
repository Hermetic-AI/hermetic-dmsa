# 03 共享相关性修复 B｜本人决定、留空和例外

**已锁定**。已通知协调取快照，未提交。只改三个内核文件及一个新增测试文件。未改既有英文输出与属性模块、共享入口、默认开关、协议、旧题、旧测试或评分。分支与费率由协调处理。

## 原因及改动

- 来源要求和输出格式曾混入事实词集合。查本人决定时，原句即使明确表态，也会因缺少“只看我的记录”等文字被丢弃。英文 blank 也未触发明确留空路径。
- 英文 exception 曾只作同名普通词，导致正文 except 不能命中。可选背景句的句首大写词也可能被当作原句必须含有的专名。
- 在 `relevance_intent.py` 连接新增的 `relevance_policy.py`，从尾部逐句分离已识别的来源、留空与可选指令，另存并检查排除对象。对明确留空的本人许可或同意问题，同时核对动作、完整物品和决定，允许肯定与否定，不以他人决定、不同动作或相邻物品代答。支持有限的动名词和近义表达转换，未按题号、实体、答案或整句模板分支。上游授权仍是必要条件。
- `support_spec_lexicon.py` 让英文例外名词触发例外规格。正文仍须有实际限制标记，不能用仅提及“存在例外”代替。中英文规则额外校验对象和用户排除范围。

## 定向检查

参考知识库《RSI 与评测闭环》的分层对照经验。开发诊断只读 A 轮已公开的 `fresh/cases.jsonl` 和 `fresh/gold.jsonl`。仅三个题族各 10 对，左右各一个检索点。按原请求 user_id 先排除其他用户条目，再用本侧各 Add 原文构造候选，调用 relevant_rows。合并保留原文检查必需组、禁用范围和留空。锁定后另查例外限定，未发现缺失。

| 题族 | 有答案点保留必需组，修改前 → 后 | 正确留空，修改前 → 后 |
|---|---:|---:|
| missing_fact | 0/10 → 10/10 | 10/10 → 10/10 |
| other_owner | 0/10 → 10/10 | 10/10 → 10/10 |
| reference_exception | 10/20 → 20/20 | 无此类点 |

这些数字只反映候选过滤。该诊断未执行召回、排序、装包和最终裁判，不能换算为 A 轮成对得分。已见题不构成独立验收。

`tests/test_followup_03.py` 新增 26 项。17 项分别检查有无正例时 relevant_rows 与 pack_sets 的输出，6 项使用独立临时库从本地 HTTP Add/Search 验证跨用户隔离，3 项保留新增业务限定。HTTP 先仅写他人的相反决定，确认留空，再写本人决定，确认只返回本人原文。核心各加 02、03 和五项全开，均无真实模型。与原 test_repair_03 和 test_repair_filters 合计 **78 项通过**。Ruff、格式检查、严格 mypy、定向 git diff --check 通过。pytest-asyncio 提示默认事件循环范围将变更。

## 复跑及限制

子仓根目录 PowerShell 命令如下。缓存与临时库均隔离。

```powershell
$py = ".venv/Scripts/python.exe"
$tmp = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
$env:TEMP = $env:TMP = $tmp.FullName
$env:RUFF_CACHE_DIR = "$tmp/ruff"
$env:MYPY_CACHE_DIR = "$tmp/mypy"
$env:PYTHONPATH = "$(Resolve-Path src);$pwd"
$env:PYTHONUTF8 = "1"
$env:PYTHONHASHSEED = "0"
$env:HF_HUB_OFFLINE = $env:TRANSFORMERS_OFFLINE = "1"
$env:DMSA_RSI_MODELS = "false"
$k = "src/dmsa/memory/kernel"
$scope = @("$k/relevance_intent.py","$k/relevance_policy.py","$k/support_spec_lexicon.py","tests/test_followup_03.py")
& $py -B -m ruff check @scope
& $py -B -m ruff format --check @scope
& $py -B -m mypy --strict @scope
& $py -B -m pytest -o addopts= -p no:cacheprovider -q tests/test_followup_03.py tests/test_repair_filters.py tests/test_repair_03.py --tb=short
```

按命令中顺序，锁定版本行数分别为 299、181、299、105，SHA-256 前缀依次为 E7347D9A13D0、ADD207C102B8、44F79A27D891、08D0F9C65A5D。回退时只撤销本轮两个已有文件的增量，移除本轮新增的 relevance_policy 和专项测试，保留协调方英文修改与其他既有成果。

本人决定匹配偏保守，未覆盖任意长定语、跨句指代和所有同义改写，可选签发信息也未保证召回。不代替授权判断。未运行全仓、M5 全量、A 轮完整评测或新独立验收，未读取下一轮验收材料。统一回归、评分和算法文档由协调方负责。
