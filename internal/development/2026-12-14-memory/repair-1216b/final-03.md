# 03 整篇引文｜标题精确选择与交接

**已锁定**。仅新增 `src/dmsa/memory/kernel/quote_focus.py` 和 `tests/test_final_03.py`，分别 205、114 行，SHA-256 前缀为 `E82E391C6E62`、`C3243A80E01A`，另有本交接页。未提交。保留旧模块、配置、裁判与既有题目。参考知识库《RSI 与评测闭环》的固定变量和干扰对照方法。

## 接入约定

```python
from dmsa.memory.kernel import quote_focus

if quote_focus.wants(query, day=day):
    selected = quote_focus.decide(query, rows, day=day)
```

- `wants(query: str, *, day: str | None = None) -> bool` 仅表明有单一明确标题和全文意图。显式日期交给现有时点逻辑，请传请求中的可选日期，不补当天。
- `decide(query: str, rows: Mapping[str, str], *, day: str | None = None) -> tuple[str, ...] | None` 成功仅返回一个 chunk_id 组成的元组。未识别、无原件或存在歧义返回 None，沿用原流程，本模块不会以空元组强制拒答。
- rows 必须由共享入口提供同作用域、可见、已授权且完整的短消息。本模块不访问数据库，不推断用户、时点、版本或权限。选中后务必保留原始 rows[id] 全段，含标题、标点、例外和末尾限制，仍须由共享层和 04 做来源、预算、权限和交付逐字复核。
- 仅判断显式全文请求。把尾部附带的格式要求与标题分开，正文中出现相似词不算命中。中文支持书名号等成对标记及来源前缀，英文支持明确引号或带文档类型的命名标题。对比使用 NFC、大小写折叠和空白合并，不改写返回文本。标点和词界保留。同名完整原件即使内容相同也不任选，匹配到疑似截断或撤销的同名原件也不判唯一。

## 验证与复跑

- 本地 .venv 下 36 项专项测试全过，包括顺序互换、错来源、近似标题、正文提及、标题无正文、局部摘录、版本冲突和同名残片。Ruff、格式检查和严格 mypy 通过。使用纯函数和内存映射，无模型、无数据库。
- 已见 B 轮 quotation 10 对，左右 top_k 分别为 1 与 4。按原顺序用本侧 Add 短消息构造映射，request_id 仅作单测行标识。逐侧核对所选整条内容与 required 完整原文相同、limit_tokens 齐全且无 forbidden_scoped，20/20 通过。本模块不读取 top_k，因而这只证明两种请求对应同一原件，不证明下游最终交付。
- 只读预筛检查其余已见请求。B 其余 260 个、A 的 280 个、M5 原有 560 个，全都未触发 wants。该结果不是全链路回归成绩，也不是独立新题验收。未访问新验收题。共享层和 04 联测由协调负责。
- 边界包括未用引号且类型不明确的英文题名、多标题、局部引用与历史消歧。系统无法单凭字符串判断没有截断标记的残缺原件，或保证所有自然语言元叙述均可识别。回退时先在共享入口取消本模块注册，再移除本轮新增模块和专项测试，保留其它方向修改。

从子仓 PowerShell 复跑，缓存和临时目录独立。末段仅用于已见请求的模块检查，不写评测材料。

```powershell
$py = ".venv/Scripts/python.exe"
$p = "internal/development/2026-12-14-memory"
$m = "$p/plan-1215/m5/new"
$tempDir = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
$env:TMP = $env:TEMP = $tempDir.FullName
$env:MYPY_CACHE_DIR = "$tempDir/mypy"
$env:RUFF_CACHE_DIR = "$tempDir/ruff"
$env:PYTHONPATH = "$(Resolve-Path src);$pwd"
$env:PYTHONUTF8 = "1"
$env:DMSA_RSI_MODELS = "false"
$only = @("src/dmsa/memory/kernel/quote_focus.py","tests/test_final_03.py")
& $py -B -m ruff check @only
& $py -B -m ruff format --check @only
& $py -B -m mypy --strict @only
& $py -B -m pytest -o addopts= -p no:cacheprovider -q tests/test_final_03.py
```


```powershell
@'
from dmsa.memory.kernel.quote_focus import decide,wants
from pathlib import Path
import json,sys,collections
for s in sys.argv[1:]:
 root=Path(s)
 gold={r['case_id']:r for r in map(json.loads,(root/'gold.jsonl').read_text(encoding='utf8').splitlines())}
 count=collections.Counter()
 for r in map(json.loads,(root/'cases.jsonl').read_text(encoding='utf8').splitlines()):
  for side in ('left','right'):
   x=r[side]
   for search in x['searches']:
    q=search['request']['query'];count['all']+=1
    if not wants(q) and r['family']!='quotation':continue
    rows={a['request_id']:a['messages'][0]['content'] for a in x['adds']}
    selected=decide(q,rows)
    if wants(q):count[r['family']]+=1
    if r['family']!='quotation':
     print("OTHER",q,selected);continue
    g=gold[r['case_id']][side]['probes'][search['probe_id']]
    text=rows[selected[0]] if selected else ""
    if g['required']==[[text]] and all(v in text for v in g['limit_tokens']) and not any(v in text for v in g['forbidden_scoped']):count['full']+=1
    else: print('MISS',q,selected)
 print(root.parent.name,count)
'@|& $py -B - "$p/repair-1216b/fresh" "$p/repair-1216/fresh" "$m"
```
