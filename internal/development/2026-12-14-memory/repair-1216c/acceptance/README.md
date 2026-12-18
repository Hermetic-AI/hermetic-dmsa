# C 轮独立验收 · 2026-12-16

[主报告](report.md) · [逐点统计](empty.md) · [逐点证据](empty.json) · [逐题比较](results.json) · [输入与环境](manifest.json) · [原始归档](../../../../../benchmarks/results/repair-1216c/fresh.zip)

**在同一批 C 轮题上，全开从 15 对提高到 39 对，修复版核心通过 43 对。** 全开比原版多过 24 对，逐点仍有 6 个原本正确的检索点变空。以下仅对照 M5 verified 和本次冻结快照。正式回放限一次，本批已使用。A、B、C 题单不同，不能直接相减或相加。仅代表本地双接口检索，`official_score: null`。

## 整对改善来自哪些题族

| 同批对照 | 参照 | 候选 | 胜 / 负 / 平 | 族均差值和 95% 区间，百分点 |
| --- | --- | --- | --- | --- |
| 原全开 → 新全开 | 15/120 | 39/120 | 24 / 0 / 96 | +20.00 [1.67, 40.83] |
| 原核心 → 新核心 | 20/120 | 43/120 | 23 / 0 / 97 | +19.17 [0, 40.00] |
| 新核心 → 新核心加 02 | 43/120 | 43/120 | 0 / 0 / 120 | 0 [0, 0] |
| 新核心 → 新核心加 03 | 43/120 | 43/120 | 0 / 0 / 120 | 0 [0, 0] |
| 新核心 → 新全开 | 43/120 | 39/120 | 0 / 4 / 116 | −3.33 [−10.00, 0] |

全开与核心各自的改对题中，都有 tariff_turnover 10 对、first_day 6 对、last_day 7 对。全开另多通过 full_notice 1 对。全开的预注册题族区间下界高于零，删去任一族后增幅为 12.73 至 21.82 个百分点。核心区间触及零。七个题族在所有配置下均未通过任何一对。区间基于 12 族配对重采样，未作多重检验校正，不能推断其他任务也会得到同等收益。

## 逐点核对

**先看同版核心答对且需要证据的点。** 原版有 100 个，修复版有 120 个。原版加 02、加 03 分别有 31 个变空，修复版各 15 个变空，均无非空改错。原版全开 34 个变空、5 个非空改错，修复版全开 17 个变空、5 个非空改错。完整列表含 baseline、核心自身、04 以及核心答对空档的变化，见 [逐点统计](empty.md)。新核心加 04 的检索响应未观察到变化。新核心加 02 与加 03 的 280 个检索响应摘要彼此完全一致，不能算作两份独立证据。

**再看两版核心都答对且需要证据的 100 个点。** 分别开 02 或 03 时，原版 31 个变空点有 22 个在新版不再为空，9 个仍为空。另有 6 个新变空点，因此新版共 15 个。全开时原版 34 个变空点有 23 个不再为空，11 个仍为空，另 6 个新变空点，共 17 个。这 6 个点都是 vc057、vc101 至 vc105 右侧 p1。在 02、03、全开各自的跨版本对照中，6 个点均从正确变成空返回。对应题原本整对就未通过，整对胜负没有反映这一退步。

**新全开比新核心少过的四对均属于 full_notice。** vc083、vc084 左右侧以及 vc085 左侧共 5 点都有返回，但未保留金标要求的完整限制语。vc090 两侧均为空返回。另有 15 个检索点变空，发生在新核心原本就未整对通过的题上。检索点的空数组不能说明内部候选为何消失。

| 配置 | 缺任一必要组 | 历史正确 | 限制语全保留 | 跨作用域 | 旧值混入 |
| --- | --- | --- | --- | --- | --- |
| 原全开 | 110/250 | 15/40 | 75/150 | 56/280 | 22/280 |
| 新全开 | 64/250 | 26/40 | 101/150 | 55/280 | 27/280 |
| 新核心 | 0/250 | 30/40 | 150/150 | 104/280 | 43/280 |
| 新核心加 02 或 03 | 62/250 | 26/40 | 108/150 | 55/280 | 27/280 |

缺必要组的 64 点包括新核心已答错的点，和 17 个核心正确后变空的点分母不同。全开跨版本旧值混入增加 5 点。所有组越权命中均为 0/280，仅 20 点标有越权禁值。检索少返回内容时，暴露错误值的机会也减少，需结合漏答理解。按 [盲审记录](../audit/report.md)，70 处删除必要文字也会破坏限制语，不能重复累加失误。另有 3 对英文禁值去掉冠词后可能漏判。本轮不用于评估实际模型作答、性能或线上安全。

## 只读复核与证据

[主协议](protocol.md)、[B 轮逐点协议](supplement/protocol-b.md) 与脚本逐字节沿用，另行登记 [C 轮补充协议](supplement/protocol-c.md)。[批准记录](approval.json) 绑定输入及程序。每组 120 对、240 个单侧空库、810 个操作。4 进程并发，12 个独立进程共 2,880 个库、9,720 次操作。实际开关全部符合注册配置，无未决、错误、缺失或无效题。首次复算、压缩包解开后的复算及补充结果核验均一致。

原始压缩包 SHA-256 为 `74c937de612d6594720217afacfe5521b08f5a39bb10888e040257a20b317067`。主结果为 `f6856e2a4d4bf0ba7bbb1b76301d62b774bcc37b86cba996fc58ef9e33d520a0`，逐点结果为 `2bbeb74d285db900ada3787a00dbc8b0f29d908632303a706c4aba21808faa1e`。原始压缩包保留主结果及每组请求、判定和环境，独立补充文件放在本目录。使用 hermetic-dmsa 根目录的虚拟环境执行以下 PowerShell 命令即可复核。脚本仅使用冻结裁判和已记录的检索结果，不重复回放。

```powershell
$c = 'internal/development/2026-12-14-memory/repair-1216c/acceptance'
$z = 'benchmarks/results/repair-1216c/fresh.zip'
$t = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
if ((Get-FileHash $z).Hash -ne '74c937de612d6594720217afacfe5521b08f5a39bb10888e040257a20b317067') { throw 'archive mismatch' }
Expand-Archive -LiteralPath $z -DestinationPath $t
.venv/Scripts/python -B "$c/supplement/point_changes.py" $t $c --verify
.venv/Scripts/ruff check --no-cache $c
.venv/Scripts/mypy --strict --cache-dir "$t/mypy" $c
```

以下只读检查用于定位交集中新变空的点，且与正式主报告的跨版逐点退步核对。

```powershell
@'
import json, sys
from pathlib import Path
base = Path(sys.argv[1])
common = json.loads((base / "empty.json").read_bytes())["common_comparisons"]
results = json.loads((base / "results.json").read_bytes())["comparisons"]

def keys(items):
    """按题号、所在侧和检索点编号对齐。"""
    return {(p["case_id"], p["side"], p["probe_id"]) for p in items}

for arm in ("core_02", "core_03", "full"):
    old = keys(common["old_" + arm]["lost_points"])
    new = keys(common["new_" + arm]["lost_points"])
    comparison = results[f"new_{arm}_vs_old_{arm}"]
    assert new - old == keys(comparison["probe_regressions"])
    sys.stdout.write(f"{arm} {len(old-new)} {len(old&new)} {sorted(new-old)}\n")
'@ | .venv/Scripts/python -B - $c
```
