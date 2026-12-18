# 12 组独立验收

## 正式结论

[完整报告](report.md) · [逐组逐族及逐题变化](results.json) · [运行清单](manifest.json) · [冻结授权](approval.json) · [原始归档](../../../../../benchmarks/results/repair-1216/fresh.zip)

2026-12-16，独立审定后首次回放 12 族各 10 对。12 个进程共完成 9,720 次操作，2,880 个单侧空库。五项开关均与产品读数一致，无无效题、缺失点、接口错误或未决。首次汇总及从压缩包重新解出的只读复算一致。此批已经使用，后续修复若再用只能算回归。

| 对照 | 原版 | 修复版 | 改对 / 改错 | 差值和 95% 区间，百分点 |
| --- | --- | --- | --- | --- |
| 全开 | 25/120 | 30/120 | 13 / 8 | +4.17 [−12.50, +23.33] |
| 核心 01+05 | 32/120 | 45/120 | 13 / 0 | +10.83 [0, +26.67] |

两项区间都含零。全部改对来自生效日 8 对、到期日 5 对。删去任一族后，全开变化从 −2.73 到 +9.09 个百分点，核心从 +4.55 到 +11.82 个百分点。该批没有证据支持把效果推广到其他题族。

- **全开退步的 8 对都在右侧返回空数组。** `missing_fact` 有 fold1101 至 fold1105，`other_owner` 有 fold1201、fold1203、fold1205。全开缺必要证据的点从 100 个降至 87 个，生效日和到期日共少了 23 个，另两个题族各多 5 个。只看总数会漏掉局部退步。
- **核心有新增漏答。** 旧版核心在 260 个有必要组的点中无缺组。新版缺 7 个，其中到期日 5 个空返回，生效日 2 个仍返回内容但缺必要依据。这些点原本均未通过，整对胜负表看不出来。
- **02 和 03 均未显示增益。** 同一版内，核心加 02、核心加 03 和全开两两对齐后 280 个检索响应摘要完全一致。以下结论不能当作三份独立证据。相对新核心各改对 2 对、改错 17 对，差值 −12.50 个百分点，区间 [−25, 0]。新核心缺必要证据 7/260，全开 87/260。限制词全保留从 80/80 降至 30/80。追加 04 对核心的两版响应均无变化，未观察到独立收益。
- **仍存在覆盖缺口。** 所有组历史正确 10/40，越权 0/280，只有 20 个点标了越权禁值。全部配置在 branch_filter、revision_middle、revision_tail、withdrawal 四族均为 0/10。裁判对特定人工改写的盲区见 [独立审查](../audit/REVIEW.md)，这些额外测试不计分。

## 数据与校验

- [预注册协议](protocol.md)规定分母、主次比较、区间和不可比条件。[注册摘要](registration.json)绑定协议和四份脚本，SHA-256 为 `ccf393f0db8e0185a210b8b828c72c33d2bfec9981eea7a9f60511a66d07cdd6`。
- [公开 V2 预演归档](smoke.zip)的 SHA-256 为 `00e12b3917123f519ceab9dd4a8b278d7ef3743b97f2a99594d8b213ad562608`。两个版本标签均指向 M5 verified，13 族 25 对，12 个独立进程，共 600 个单侧空库和 2,052 次操作。同配置两次的全部响应摘要与整对结果一致。独立只读复算一致。
- 在五份独立的临时预演副本里分别篡改产品开关读数、请求编号、判定、压缩归档字节和汇总通过率，复算均拒绝。开关和请求两项同时重新计算了压缩文件摘要，仍由 06 的计划、开关、响应和判定复核捕获。
- 本地双接口代理指标，`official_score: null`。总运行次数和并行进程数不增加独立题目数量。

## 只读复算

在 hermetic-dmsa 根目录下的项目虚拟环境中运行。复算会临时解包已登记的 M5 旧版裁判，读取逐请求归档，并检查重建的 results.json 和 report.md。无需启动产品或模型。请保持协议、脚本和题单字节不变，包括换行。

```powershell
$a = 'internal/development/2026-12-14-memory/repair-1216/acceptance'
$t = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath "$a/smoke.zip" -DestinationPath $t
.venv/Scripts/python -B "$a/accept.py" verify --output $t
$f = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath 'benchmarks/results/repair-1216/fresh.zip' -DestinationPath $f
.venv/Scripts/python -B "$a/accept.py" verify --output $f
.venv/Scripts/ruff check --no-cache $a
.venv/Scripts/mypy --strict --cache-dir "$t/mypy" $a
```

`accept.py` 校验快照并分配进程，`recount.py` 回放并独立复算，`paired.py` 比较同一份题单的各组，`render_report.py` 生成报告。每个运行目录中，manifest.json 记录运行环境、程序和输入摘要，按组保存 .json.gz 逐请求原文及 .json 判定，results.json 给出全部比较和各组原始文件的 SHA-256。

正式压缩包 SHA-256 为 `68ecae4263d428315aa4b7afc49912c04c8d43611de87a0765c8b49c67d1447f`，results.json 为 `7de0bafc91bcbbbcd324ff23849d736ac8721ad3f3b522052d7b6f6fdd647a79`。报告中的逐族结论、胜负和分母来自预注册比较。本页进一步逐点分解了漏答来源及相同响应，供排查用，未重新评分或重复运行。
