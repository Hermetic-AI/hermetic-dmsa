# 输出协议 / 编辑表示改造 · 立项讨论稿（2026-12-12）

> 状态：**讨论稿，待决策**。触发背景：1208 方案 P0 第 1 行预算/模型杠杆阶梯阴性收口
> （8B/14B/32B × 预算 256→1024 全部 `baseline_pass` 0/8），P0 表标注
> 「下一步需输出协议/编辑表示改造，另行立项」。本文汇总已有实测证据、给出选项与实验阶梯。
> 红线不变：不动冻结计划与既有结果、不放宽门禁、不伪造数字、不 commit/push。

## 一、失败明细（32B out1024，冻结 factorial 8 行，2026-12-12）

来源 `benchmarks/results/budget-ablation-1212-32b-out1024.json` 逐行 `final_error`：

| 任务 | edit_status | test_exit | 错误 |
|---|---|---|---|
| boltons（2 行中 1 行）| invalid_edit | — | `Python syntax: unterminated string literal (detected at line 1207)` |
| humanize ×2 | invalid_edit | — | `Python syntax: unexpected indent at line 284` |
| boltons ×1 / marshmallow ×2 | edited | 1 | 内容错（应用了但测试不过）|
| tenacity ×2 | edited | 2 | 测试收集失败（exit 2，unscorable）|

三分法：

1. **载荷转义损坏（3/8 行）**：行区间 JSON 协议把多行代码塞进 `replacement` 字符串值，
   schema 约束解码在引号/换行上产生转义损坏，落地后 Python 语法不合法。
   既有 `generation_cache.REPLACEMENT_CAPS = (610, 400, 200)` 只兜残缺载荷，不治转义。
2. **缩进损坏（humanize 2 行）**：`unexpected indent`——多行 replacement 的缩进在解码中被破坏。
3. **内容错（5/8 行）**：编辑表示治不了，是证据使用/模型能力问题（既有结论：
   `used_file_only` / `evidence_present_but_unused`）。

## 二、已试编辑表面一览（全部为冻结/配对输入）

| 编辑表面 | 语料 | 行数 | 通过 | 出处 |
|---|---|---|---|---|
| 行区间 JSON（默认 SCHEMA）| 冻结 factorial 8 × 8B/14B/32B × 256–1024 | 各 8 | **0** | budget-ablation-1208-8b / 1209-14b* / 1212-32b |
| 语句菜单（`at`+`replacement`，列零、编辑器恢复缩进）| cattrs 4 题 × 2 噪声 | 8 | 0 | cattrs-statements.json |
| 语句预算分配（同上 512 上限）| cattrs | 8 | 0 | cattrs-allocation.json |
| 查询范围 / 压缩历史 / 派发读 | cattrs / public | 8 / 8 / 16 | 0 | cattrs-query-scope / cattrs-compact / public-dispatch-read |
| 行为门控四臂（unchecked/off/explain/repair 的 factorial 部分）| public 行为题 4 × 8 | 32 | 0 | public-behavior-factorial.json |
| **行为门控 + 分支修补（branch_mode=repair）** | public 行为题 | 32 | **2** | public-branch-repair.json：e27fc051 在 repair 臂 2/2 重复通过；off/explain 同题 behavior_mismatch——**唯一非零信号** |
| 真实修复可表达性 oracle（语句菜单）| cattrs 1 题 | — | 可表达 | cattrs-edit-oracle.json（gold 落地 `target_exit=0`）|

## 三、判定

- 第 1、2 类失败对症的是**输出协议**：需要一种不让代码经过 JSON 字符串转义的输出格式。
  候选：**SEARCH/REPLACE 代码块**（raw-text 协议，锚定串匹配已展示行后换算行区间落地）。
- 语句菜单能治缩进（列零 + 编辑器恢复缩进），但其 `replacement` 仍是 JSON 字符串值，
  治不了转义损坏；且 cattrs 语句对照已实测 0/8。
- 行为门控 + 分支修补是唯一实测翻题机制，但它修的是「内容错」类（第 3 类），
  且适用形状窄（单 return 的分支形状，见 `branch_repair.py`）；与编辑表示正交，留作第二杠杆。

## 四、选项

| 选项 | 内容 | 对症 | 风险 / 成本 |
|---|---|---|---|
| **A · SEARCH/REPLACE 块编辑器** | 新模块 `benchmarks/coding/search_replace.py`：模型输出 raw-text ```search/replace``` 块，唯一匹配已展示行后换算行区间，复用 `apply_edits` 落地与语法校验；生成不带 schema 约束 | 第 1、2 类 | 输出 token 略增；匹配失败即 invalid_edit；完全加法，不动公共 API |
| B · 语句菜单上冻结子集 | `statement_edits=True` 跑冻结 factorial 配对 | 第 2 类 | 已在 cattrs 实测 0/8；天花板受「gold 语句须在展示菜单内」限制 |
| C · 行为门控 + 分支修补迁移 | 父测试历史回放做 gate（`parents()` 已有，无判分泄漏），branch_mode=repair | 第 3 类 | 机制窄；预期翻 0–2 题 |
| D · 全文重写 | — | 全部 | 输出预算不现实（1024 不够写整个文件），**不建议** |

## 五、建议实验阶梯（每档：冻结 factorial 8 行、32B out1024 配对，判分口径不变）

0. **确定性 oracle（不耗模型预算）——已实测（2026-12-12，`benchmarks/results/edit-surface-oracle-1212.json`）**：
   逐题抽取真修复（`revision→task` diff，测试文件改动由判分侧消费、单独计数排除），
   检查 gold 行区间/插入锚点是否落在可编辑展示面（excerpts + 冻结补读）内：

   | 任务（×2 噪声）| gold 源码 hunk | 可表达上限 | 判定 |
   |---|---|---|---|
   | humanize ca892 | 1 处改行（number.py:285+2）| **是** | gold 全在展示面内 |
   | marshmallow 5761 | 1 处改行（fields.py:713+1）| **是** | gold 全在展示面内 |
   | boltons 673e | 1 处改行 + 1 处插入（strutils.py:61 / 1326）| **否** | 行 61 未展示、插入锚点未展示 |
   | tenacity 815c | 3 处插入（`__init__.py`:61/688、wait.py:115）| **否** | 锚点全未展示，`__init__.py` 整文件不在展示面 |

   **结论（改写 P0-1 口径）**：冻结 factorial 的 0/8 是两个原因的合流——
   (a) humanize 行是编辑表示问题（32B 两行 `invalid_edit`，缩进/转义损坏，可被 A/B 档对症）；
   (b) marshmallow 行是内容/能力问题；(c) **boltons/tenacity 4/8 行在「只编辑展示行」纪律下
   结构性不可达**，任何编辑表示都救不了——这是定位器（excerpts + 冻结补读）覆盖不足，
   不是模型或协议问题。该子集 `baseline_pass` 的结构性上限是 4/8 行（2/4 任务）。

1. **A（sr 臂）**：SEARCH/REPLACE 编辑器实测，配对 `budget-ablation-1212-32b-out1024.json`。
   **协议修订（2026-12-12，实测触发五处系统性伪影）**：模型输出有五类伪影——
   (a) 把展示面的「N|」行号前缀抄进块内；(b) JSON 习惯引号转义（`\"`/`\'`）；
   (c) 每行行尾带字面量 `\n`；(d) 上下文行复述失真（改行精确、上下文想当然）；
   (e) 块整体缩进平移（humanize 把 8/12 空格写成 4/8，内容逐字正确）。
   解析器 SEARCH 侧容错阶梯「原样 → 剥行号前缀 → 剥行尾字面量 `\n` → 剥一层引号转义」
   （累积），恒定缩进平移命中后替换行同量回锚，每档由唯一落位校验把关；整块落不上时
   **剪纯上下文救援**（两侧相同的未命中行可剪，只留精确连续核心；两侧不一致的未命中行
   含编辑意图照旧拒绝；核心行歧义不许缩档）。**REPLACE 侧与 SEARCH 侧解耦独立择优**，
   在「原样 / 剥行尾 \n / 再剥引号转义」间按落地后整文件 `compile` 成立者取值
   （口径同 `edit_application`），转换越少越优先。只编辑已展示行的纪律不变。
   产物按「旧回执不删」：v0 `edit-surface-1212-32b.json`、`-rerun.json`（仅剥前缀）、
   `-rerun2.json`（REPLACE 同变换）、`-rerun3.json`（未含行尾 `\n` 档）、
   `-rerun4.json`（未含剪上下文）、`-rerun5.json`（未含缩进平移）为过程口径，
   **权威产物为 `edit-surface-1212-32b-rerun6.json`**（全部档就位后统一复判；
   已完成生成因请求体不变命中缓存零成本复判）。
2. **B（statement 臂）**：语句菜单实测，同配对（进行中）。
3. 若 A/B 在可表达 4 行上仍 0/4：**C 迁移实验**；再不行则按决策点 2 处理。

**实测补记（2026-12-12 收口，权威产物 `edit-surface-1212-32b-rerun6.json`）**：
A/B 均已实测完毕——sr 臂 `edited` 3/8（humanize 双行经五类伪影修复后编辑落盘，但改错
位置：落在 261-263 的 `int(value)` 而非 gold 285 区的 `rounded_value` 进位，
`test_intword_rounding_rollover` 仍挂；marshmallow 为「4 行并 1 行」重构式改法，
行数不等无法安全融合，照旧拒），statement 臂 `edited` 8/8 但测试全挂；
**两臂在可表达 4 行上 `pass` 仍 0/4**（对基线 delta 全 0，基线 0/8）。表示层能救的
已全部救回，剩余失败是内容能力（改错位置/重构式表达）与结构性表面覆盖（oracle 4/8
上限）——决策点 3 的前提已触发，按其分支待拍板。

结果写新文件（`benchmarks/results/edit-surface-*.json`），产物无 `official_score`
字段、本地代理指标（沿 1208-8b 口径）。

## 六、决策点（待你确认）

1. SR 的 SEARCH 块匹配**限定在已展示行内**（保持「只编辑展示行」证据纪律）——请确认。
2. **（oracle 后新增，最关键）** boltons/tenacity 4/8 行 gold 结构性不可达，怎么处理：
   (a) 把 P0-1 的 `baseline_pass` 主张收窄到 gold 可表达的 4 行（humanize/marshmallow）；
   (b) 放宽定位器（允许 solver 按需补读目标行——`chain_read.targeted` 机制已有）；
   (c) 把结构性不可达的题从冻结子集换掉（破坏冻结、需重议）。
3. 若 A/B 在可表达 4 行上仍 0/4：是继续投入更重的协议（如整函数重写），还是就此关闭？
4. 本改造属评测协议，不动 `docs/paper-mapping.md`；若后续把 SR 设为默认协议再同步算法文档——请确认。
