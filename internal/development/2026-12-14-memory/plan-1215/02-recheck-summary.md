# 02 库内证据复查 · 2026-12-15 实测与交接

**保留默认关闭。** 最值得继续试的是首轮只拿到修订号或例外编号、目标正文与问句缺少共同词的查询。在相同候选行数、相同旧值过滤下，这两题仍由错变对。普通金额更正也能靠加宽召回解决。样本很小，未证明生产净收益。

依据为本地工作树 `c4127c6` 加第一轮未提交改动，按 [02 任务书](02-recheck.md) 与 [05 读取约定](05-contract.md) 执行。参考本地知识库《RSI 与评测闭环》，只按最终可见正文判断纠错。没有读取封存题、调用模型或接入外部服务。以下均为临时 SQLite 和本地进程内 HTTP 的合成开发样例，不是正式成绩。

## 修复前后

| 最小输入 | 修改前实测 | 修改后实测 |
|---|---|---|
| 同用户写入 `alpha reference note.`、`beta reference note.`，两条 reference 目标，总上限 1 | 1 次调用，4 条 SQL，返回 2 行 | 1 次调用，1 条 SQL，返回 alpha 1 行 |
| 已有 a×95，前插更正 b×45，top_k=2、100 字 | b、a 共 140 字，尚未计分隔符 | 仅 b，共 45 字 |
| 旧文「国内出差，住宿上限为500元，后续以修订通知为准。」与「从2025年起，国内出差住宿上限改为600元。」问「500元的住宿上限还有效吗？」 | 先返回 600，又以事实来源返回 500 | 只返回 600。已在首轮，补查 0 次 |
| 只命中「北岸差旅额度详见修订 R7。」问「北岸差旅额度是多少？」 | 关闭时只交付原指针 | 补回并交付「修订 R7：上限改为650元。」 |

前两项是 B1 模块实测。第三项是修改前后的入口回归。第四项是新版本开关对照。旧起步测试修改前 45 通过、3 失败，均涉及旧值回流。旧测试曾要求纯状态异常触发、从已隐藏行查住址、装包后插入事实和保留超额内容，已按新约定改成禁止这些行为。部分原测试移到 `test_recheck_02_controls.py` 以满足行数限制。

- 旧实现逐目标取满额度，事实和正文分别取数，随后逐行回放状态。现在一次带参数的 SQLite 查询合并目标、回放状态、按切片去重，再统一 LIMIT。编号有边界，R70 不占 R7 的名额。独立端口保留原调用参数。默认最多 2 个目标、8 行、1 条取证 SQL，绝对截止时间与内部 100 ms 防护取较早者。100 ms 是本轮实现的单次取证保护值，不是产品时延承诺。锁等待及 SQLite 进度检查共用截止时间，迟到整批丢弃，失败不重试。通用同步替身只能拒绝迟到结果，不能抢占其执行。
- 只用首轮前 8 条产生线索，在全部已召回候选里检查是否已有正文。纯争议、纯失效、只有编号标签、已知答案不再各自触发。首轮已有同范围明确替换时沿用旧值保护，单列其收益。未命中引用仍可能空读，不能提前知道库外或未来记录。
- 旧路径只给普通追加项计费，更正直接前插，原事实还可能换 ID 再次出现。现在事实索引只用于找原件，新增切片重新过同一策略闸门，采用可见区间后才判断替换，进入正常装包。沿现有 `extra_hits` 位置传递 `DeliveryLimits` 给末端复核。计入原文头、说明、换行和 `SEPARATOR`，按整个拼接结果调用 `estimate_tokens`。补回的原件若被截残，保守舍弃。旧形态的直接合并函数仍支持已渲染 SearchHit，按更正、原结果、追加顺序计费。

## 四组实际 HTTP 对照

[逐题记录、31 次热态计时与宽度校准](02-recheck-results.json) · [默认候选宽度复验](02-recheck-width.json) · [离线复放脚本](../../../../tests/test_recheck_02_replay.py)

每臂重建空库，只通过 `/add` 写入指针、目标及 32 条同主题干扰，再经 `/search` 查询。固定 top_k=1、最多 128 个估算 token、320 字（tight 为 190 字），关闭邻居与稠密召回，其余创新开关为 0。首轮宽度 1，present 为 2。评分在返回后比对去来源头的完整正文。无解要求保留指针且不编造，tight 要求空结果；“符合预期”含这类安全结果。

| 查询策略 | 符合预期 | 含旧值 | 候选总行 | Search SQL | P50 / P95 毫秒 | 02 相对该组 W/L/T |
|---|---:|---:|---:|---:|---:|---:|
| 关闭 02 | 5/10 | 3 | 11 | 162 | 4.392 / 5.334 | 5/0/5 |
| 等行数加宽 | 5/10 | 3 | 15 | 162 | 4.425 / 5.639 | 5/0/5 |
| 近似等延迟加宽 | 5/10 | 3 | 95 | 162 | 4.860 / 6.598 | 5/0/5 |
| 02 规则 | 10/10 | 0 | 15 | 198 | 5.198 / 6.655 | — |

等行数逐题核对“首轮通道合并后的唯一候选数 + 补查实际返回行数”。此数不含 SQLite 内部扫描、已有 ID 的元数据装配和状态检查。Search SQL 为逐题单次审计的 SQLite trace 总数，剔除双横线开头的内部注释语句。比关闭多 36 条，其中装配及取 epoch 各 10 条、批查与批查后代次复核各 8 条。1 条上限只指批量取证。等延迟臂在 2/4/8/16/32 中用独立 9 轮中位数选择较宽档位，正式计时另热身 3 轮、轮换起始组，每组 310 次，P95 取向上取整的近邻秩。整体尾延迟相近，逐题并未严格等时，如 future 受快照限制只能看到 1 行。02 相比关闭的 P95 增加约 1.32 ms。

### 单独核算补查收益

额外三组通过内部注入零读取额度，保留 02 同一过滤逻辑，仍检查 HTTP 返回。原宽零读 6/10，等行同过滤 8/10，按已校准宽度再套同过滤 7/10。后者不另做等时承诺。三组仅用于归因，未单独计时。W 表示 02 由错变对，L 相反，T 平。下表“普通”对应关闭、等行、近似等时三组，它们逐题胜负相同。

| 样例 | 取证 SQL / 行 | 补查毫秒 | 新增 / 交付 | 普通 | 原宽零读 | 等行同过滤 | 等时宽度同过滤 | 02 返回 |
|---|---:|---:|---:|---|---|---|---|---|
| pointer | 1/1 | 0.433 | 1/1 | W | W | W | W | R7，650 元 |
| correction | 1/1 | 0.719 | 1/1 | W | W | T | T | 500 改 650 元 |
| condition | 1/1 | 0.657 | 1/1 | W | W | W | W | E9，冬季 720 元 |
| present | 0/0 | 0 | 0/0 | W | T | T | T | 已有 650 元 |
| healthy | 0/0 | 0 | 0/0 | T | T | T | T | 原 650 元 |
| missing | 1/0 | 0.647 | 0/0 | T | T | T | T | 原指针 |
| cross | 1/0 | 0.574 | 0/0 | T | T | T | T | 原指针 |
| future | 1/0 | 0.643 | 0/0 | T | T | T | T | 原指针 |
| prefix | 1/0 | 0.601 | 0/0 | T | T | T | T | 原指针 |
| tight | 1/1 | 0.779 | 1/0 | W | W | T | W | 空，未交付新值 |

10 题触发 8 次，空读 4 次，实际多读 4 行，4 个合法新增，3 个真正进入响应。相对原宽零读有 3 次可见纠错、0 次带坏，折合每百次尝试净 37.5 次；相对等行同过滤只剩 2 次，折合 25 次。仅为 8 次触发的比例换算，重复计时不增加题数。present 和 tight 均未计为新增证据纠错。

### 默认宽度残留反例

仅将 candidate_limit 恢复为当前 240，关闭 5/10、开启 9/10，触发 6/10。tight 首轮已有完整更正，未补查，500 元旧值未回流。输入为旧条款「国内出差，住宿上限为500元，后续以修订通知 R7 为准。」、新条款「修订 R7：国内出差住宿上限改为650元。」后接 18 次「附录说明。」及脚本中的归档干扰。问「国内出差，住宿上限为多少元？」。190 字预算预期空或明确缺口，实际返回「国内出差附件归档说明，第4份文件由文控部门保管。」。请 03 验证没有完整组时的回退，05 联调后再交 06 独立复验。此处未改装包器或金标。

## 文件与联调

- `src/dmsa/memory/coding/recheck_lookup.py` 管 SQL、白名单、版本和有效期。核内 `recheck_types.py`、`recheck.py`、`recheck_signals.py` 管预算和触发，`recheck_merge.py`、`support_recheck.py` 管候选、复核和诊断。测试为原三文件及新增 `test_recheck_02_budget.py`、`test_recheck_02_controls.py`、`test_recheck_02_replay.py`。
- 03/04 取 `CandidateSet.ranks` 与 `report.outcome.rows` 的合法新增、来源 ID、版本、消息及字符区间，`merge.superseded_ids` 为更正关系中的旧来源。报告里 `merge.delivered_ids` 只是预计顺序。必须用真实响应 ID 调 `report.diagnostic(final_ids)` 才能判定交付。日志 `recheck.packed` 在入口最终代次复核之前，逐题 JSON 使用 HTTP 实际返回。诊断只保留编号摘要、内部来源 ID、快照、耗时及错误类型，样例正文由外部测试记录。
- 05 保持共享入口、默认策略、配置、迁移及协议不变。当前入口传 scope、known_rev、valid_at，前后检查 epoch。内部 `recheck_stage` 可另接 `allowed_ids`（切片 ID）、`epoch`、`budget`。现入口没有单独传来源白名单或统一截止时间，按 scope 授权，在阶段内读 epoch；细粒度授权仅模块验证。D11 请由入口显式传入并对最终组统一结算，尤其是 04 更短完整片段、03 缺组回退和最终代次失败上报。未验证时间戳单独回看、跨进程抢锁、真实线上分布和全仓测试。
- 关闭或回退用原设置 `SearchPolicy(recheck=0)`。本次无数据库变更；源码回退只需还原这六个 02 模块及对应测试到本轮前状态。勿整体重置多人工作树。

## 复现

在 hermetic-dmsa 目录执行。测试仅禁用全仓默认报告生成，定向覆盖率单独计算。02 测试 72 通过、0 失败；含相邻模块回归共 205 通过、0 失败，六个源文件合计覆盖率 91%。12 个 Python 文件 Ruff、格式及 mypy 均通过。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYTHONUTF8 = '1'
$py = '.venv/Scripts/python.exe'
$tests = @('tests/test_internal_recheck.py','tests/test_recheck_lookup.py','tests/test_recheck_wiring.py') + @(Get-ChildItem tests/test_recheck_02*.py -Name | ForEach-Object { "tests/$_" })
$files = @('src/dmsa/memory/coding/recheck_lookup.py','src/dmsa/memory/kernel/recheck.py','src/dmsa/memory/kernel/recheck_merge.py','src/dmsa/memory/kernel/recheck_signals.py','src/dmsa/memory/kernel/recheck_types.py','src/dmsa/memory/kernel/support_recheck.py')
& $py -B -m pytest -o addopts= -q --tb=short @tests
$env:COVERAGE_FILE = Join-Path $env:TEMP "recheck-02-1215.coverage"
& $py -B -m pytest -o addopts= -q --tb=short @tests tests/test_joint_01_05.py tests/test_feature_switches.py tests/test_support_state.py tests/test_support_rules.py tests/test_evidence_integration.py tests/test_evidence_render.py tests/test_evidence_sets.py tests/test_support_groups.py tests/test_support_spec_lexicon.py tests/test_scope_joint_01.py tests/test_scope_local_updates.py tests/test_support_phase05.py --cov=dmsa --cov-report=
& $py -B -m coverage report --include='*/coding/recheck_lookup.py,*/kernel/recheck.py,*/kernel/recheck_signals.py,*/kernel/recheck_merge.py,*/kernel/recheck_types.py,*/kernel/support_recheck.py' -m --fail-under=80
& .venv/Scripts/ruff.exe check @files @tests
& .venv/Scripts/ruff.exe format --check @files @tests
& .venv/Scripts/mypy.exe --follow-imports=silent @files @tests
& $py -B -m tests.test_recheck_02_replay > "$env:TEMP/02-recheck-results.json"
& $py -B -m tests.test_recheck_02_replay --default-width > "$env:TEMP/02-recheck-width.json"
```
