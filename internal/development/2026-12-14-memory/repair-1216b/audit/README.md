# 独立盲审：题面封存与裁判复核

本目录只验证题面和金标。没有调用产品检索或真实模型，没有打开旧题库或产品结果，因此不能据此证明历史题库中的重复率，也不能把验题通过数当作产品得分。官方分留空。

## 1 盲推｜先读题面

依据通用解析和判分规则，逐项核对两侧的受控差异。对每个检索点，先从输入消息中选出应该返回的原文，再把其余原文分别标成非现行值、其他范围或其他用户和记录册。原文归属是判断依据。直接引用整条消息可以避免先猜出题人将选用哪个短语。

[seal.json](seal.json) 记录了题面、四个初始脚本和 [blind.jsonl](blind.jsonl) 的摘要。盲推文件在接触金标前已封存。封存脚本禁止覆盖已有文件。

## 2 核对｜保留初筛并复核

[sign.py](sign.py) 中的 `verify` 做子串初筛。有一处短单位是另一长单位的前缀，初筛错误地把两条消息都当作来源。初筛逻辑和封存摘要保持原样。[post/confirm.py](post/confirm.py) 对全部必要组分别调用正式裁判，移除其他组、限制词和禁值的帮助，核对每组实际能由哪条输入独立支持。所有 320 组与盲推证据一一对应。约束词和禁值也单独做了反例检查。

[audit.json](audit.json) 是最终凭证。`blind_raw_substring_screen` 保存尚未按词边界核查的初筛计数。`encoding_required` 与 `encoding_limit` 反映整条原文、短语、组序和限制词标注之间的写法差异。对应结论以 `matched_sources`、删组和混入测试为准。70 条分类差异经复核采用金标，详见凭证中的 `review`。各项负例在同一批题上构造，不能相加视为独立样本。

## 3 复核｜只读重算

在子仓根目录运行下列命令。先检查原件摘要，然后重新构造各类正反例，再核对统计与凭证一致。命令仅在当前 PowerShell 会话中临时设定导入路径，不会重新签发或改写封存文件。

```powershell
$env:PYTHONPATH = ".;internal/development/2026-12-14-memory/repair-1216b/audit"
@"
from post.confirm import GOLD, REPORT, SEALED, checked, compare, ensure, exercise
from post.confirm import integrity, json, load_gold, validate_groups
integrity()
cases, prior, truth = checked(), load_gold(SEALED), load_gold(GOLD)
proof = json.loads(REPORT.read_bytes())
ensure(compare(cases, prior, truth) == proof["blind_raw_substring_screen"], "screen")
checks = exercise(cases, prior, truth)
checks.update(validate_groups(cases, prior, truth))
ensure(checks == proof["checks"], "checks")
"@ | & .venv/Scripts/python.exe -B -
```

命令成功时退出码为零。凭证本身的 SHA-256 另经协调方签收。
