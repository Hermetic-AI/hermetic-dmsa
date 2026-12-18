# B 轮独立验收 · 2026-12-16

[正式报告](report.md) · [逐点变空](empty.md) · [变空点编号](empty.json) · [主结果](results.json) · [运行清单](manifest.json) · [原始归档](../../../../../benchmarks/results/repair-1216b/fresh.zip)

**整对多通过 8 对，部分原本正确的检索点却开始返回空数组。** 本批只在同一份 B 题单上比较 M5 verified 与本次修复快照。与 A 轮的题单不同，成绩不得直接相减。各批正式回放仅限一次。B 轮已执行，今后只能作为已见回归题。官方分留空，`official_score: null`。

## 按预注册规则统计

每组 12 族，每族 10 对，每侧新建空库。四进程并发，12 个独立进程共使用 2,880 个单侧库，完成 12,960 次操作。所有组开关读数符合注册配置，无未执行、接口错误、待审或无效题。压缩包逐文件核验后解包，从逐请求记录复算主报告与补充报告均一致。

| 同批对照 | 参照 | 候选 | 胜 / 负 / 平 | 等权差值与 95% 区间，百分点 |
| --- | --- | --- | --- | --- |
| 原全开 → 新全开 | 1/120 | 9/120 | 8 / 0 / 112 | +6.67 [0, 16.67] |
| 原核心 → 新核心 | 0/120 | 8/120 | 8 / 0 / 112 | +6.67 [0, 16.67] |
| 新核心 → 新核心加 02 | 8/120 | 9/120 | 1 / 0 / 119 | +0.83 [0, 2.50] |
| 新核心 → 新核心加 03 | 8/120 | 9/120 | 1 / 0 / 119 | +0.83 [0, 2.50] |

- 新旧版的 8 对改善集中在生效与到期两族，各 4 对。新版 02 或 03 相对新版核心多通过的一对来自 quotation。12 族中仍有 9 族的全部组均为 0/10。两项主区间都含零，尚不能确认跨族稳定改善。
- [补充预注册](supplement/protocol-b.md)以同版核心答对且需要证据的检索点为分母，整对失败也保留其中已答对的点。旧版开启 02 或 03，各有 **9/42** 个此类点变成空返回。新版各有 **15/54** 个，其余 39 个仍答对。分母不同，下面进一步按相同检索点核对。
- 新核心、新核心加 02、加 03 分别在 54、135、130 个点漏掉至少一组必要证据，分母 260。历史正确从核心的 30/40 降至两者各 25/40，限制词全部保留从 105/130 降至两者各 49/130。新全开比旧全开缺必要证据的点从 117 增至 130，需证据却空返回的点从 87 增至 103。
- 所有配置越权命中 0/280，只有 40 个检索点标注了越权禁值。新全开仍有 105/280 个点混入其他作用域内容，50/280 个点把旧值当现行。题面和证据组复核见 [独立盲审](../audit/README.md)。空返回减少了暴露错误值的机会，需要结合漏答看。检索接口的结果无法单独判断过滤或删除发生在哪一步。

## 补充排查，同一批次内匹配相同检索点

本段为主报告之后的探索性只读核对，不更改主指标和预注册分母。题号、左右侧和检索点编号均相同才配对。

两版核心都正确且需要证据的交集为 42 点。在这 42 点内，旧版开启 02 或 03，各有 9 点变空。新版开启 02 或 03，各有 15 点变空。原有 9 点均保留在这 15 点中，**新增的 6 点分别是 m09_04 右侧 q1、m11_06 到 m11_10 左侧 q1**。新版两个配置的 15 个变空点完全相同，其中 quotation 9 点、snapshot 5 点、absence 1 点。两者不能算两批独立证据。

单独比较新旧全开时，旧全开原本正确且需要证据的检索点中，有 5 点在新全开变空。两侧中任一点未过，整对就已经失败，所以这类进一步退步不会必然出现在整对胜负表。新核心加 03 与新全开在 280 个检索点的响应摘要完全一致。新核心加 02 与新核心加 03 有 10 点响应变化。不能根据分数相同推论所有响应一致。

## 只读复核

[主协议](protocol.md)和[主程序清单](registration.json)逐字节复制自 A 轮。补充工具和统计协议另用 [B 轮清单](supplement/registration-b.json) 登记。[批准记录](approval.json)绑定双签输入摘要与两份注册清单。正式压缩包 SHA-256 为 `ad586c637b6ec1591d78961900b253bc50fad164d32dac98db8224926ecd5971`，主结果为 `8640a8d900cd82711c6e92c345d5f1e4132b8cd6089146a7f76c0fc48697274e`。

在 hermetic-dmsa 根目录运行以下 PowerShell 命令。补充工具会自动调用只读主复算，检查全部归档记录及上报文档，不重复回放产品。

```powershell
$b = 'internal/development/2026-12-14-memory/repair-1216b/acceptance'
$z = 'benchmarks/results/repair-1216b/fresh.zip'
$t = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
if ((Get-FileHash $z).Hash -ne 'ad586c637b6ec1591d78961900b253bc50fad164d32dac98db8224926ecd5971') { throw 'archive mismatch' }
Expand-Archive -LiteralPath $z -DestinationPath $t
.venv/Scripts/python -B "$b/supplement/empty_points.py" $t $b --verify
.venv/Scripts/ruff check --no-cache $b
.venv/Scripts/mypy --strict --cache-dir "$t/mypy" $b
```

复核以上交集分析时，在同一终端继续执行。

```powershell
@'
import gzip, json, sys
from pathlib import Path

root = Path(sys.argv[1])

def key(point):
    return point["case_id"], point["side"], point["probe_id"]

def eligible(name):
    """读取判定为正确且原本需要证据的点。"""
    entry = json.loads((root / (name + ".json")).read_bytes())
    return {key(p) for c in entry["cases"] for p in c["probes"]
            if p["required_total"] > 0 and p["verdict"] == "pass"}

def searches(name):
    """按相同请求坐标读取实际响应。"""
    with gzip.open(root / (name + ".json.gz"), "rt", encoding="utf8") as stream:
        return {key(p): p for p in json.load(stream) if p["op"] == "search"}

common = eligible("old_core_01_05") & eligible("new_core_01_05")
assert len(common) == 42
for arm in ("core_02", "core_03"):
    old = searches("old_" + arm)
    new = searches("new_" + arm)
    before = {k for k in common if old[k]["hits"] == []}
    after = {k for k in common if new[k]["hits"] == []}
    assert before < after and (len(before), len(after)) == (9, 15)
    sys.stdout.write(str(sorted(after - before)) + "\n")
full = searches("new_full")
assert sum(full[k]["hits"] == [] for k in eligible("old_full")) == 5
for name, expected in (("new_core_02", 10), ("new_core_03", 0)):
    other = searches(name)
    assert sum(full[k]["response_digest"] != other[k]["response_digest"] for k in full) == expected
'@ | .venv/Scripts/python -B - $t
```
