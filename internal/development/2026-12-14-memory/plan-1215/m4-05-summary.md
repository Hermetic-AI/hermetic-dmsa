# 05 · M4 联合检索与交付复验

2026-12-15，使用 hermetic-dmsa 当前多人工作树。只用临时 SQLite、模拟适配器、本地 SDK 和 TestClient。未提交、未切回基线。接口见 [m4-05-api](m4-05-api.md)。

## 交接判断

**第二次接线及 05 定向联合验收通过。** 可移交协调方完成 24 组复验及大范围回归。是否进入 06 独立验收，待协调方复核。

依据协调方第二次接线交接，先用 git diff --no-index 检查差异、Get-FileHash 比对 sandbox/snapshot.json，再仅复制以下两份源码并复核 SHA-256。其余副本均未复制。接口见 m4-05-api.md 第二次接线确认。

| 文件 | 工作树原 SHA-256，与快照一致 | 合入后 SHA-256，与指定副本一致 |
|---|---|---|
| read_frame.py | d1014f7312c37a27a3c56a98552dee4258f5c2b6dfbaf368209c4b68ce402636 | acbccd3b7b540bc1167baee4d11fc16b27fd2ef3eacf9c625975391ef6b1e0df |
| search_flow.py | 206016bb57695f9e15b7e032b354482b4be9eca4fdc16335692a2029f77fb0d3 | 61c1578202f3a79f23c9ad1ace457f8cc2f3859e1548ced57557363f56df0540 |

本次仅从有权限、与查询相关的已过滤用户条款关联撤销状态，把节点 ID 传给装包。正文仍排除。单独回退本次接线时先撤掉 search_flow 的 remember_revocations 调用，再移除 read_frame 的 notices 字段、方法和透传，保留此前的授权与预算保护。

- 本次同树复跑 test_m4_*.py 共 103 通过、0 失败，7.27 秒。下方联合命令 851 通过、0 失败，36.50 秒。两组重叠。七文件含分支覆盖率 88%，其中 read_frame 95%、search_flow 92%、views 69%。八文件 Ruff、格式和严格 mypy 通过，git diff --check 无错误。未计入协调方后续新增用例。
- 本次另从同一快照 after/v2-full 与 after/confirmation-full 的 records.jsonl 逐侧独立建库，经 HTTP TestClient 顺序重放 Add/Search。54 + 18 次 Search 中，与退化快照相比，按各返回项正文末行核对有 5 + 4 次变化。政策取消通知恢复，未恢复旧授权条款。住宿两组左右侧、宠物名和护照到期年左右侧均恢复。gap-then-support 和 two-hobbies 保持原改善。未运行 06 评分。V2 24/25、确认集 8/8 为协调方交接的隔离结果。

## 第二次接线前的复现记录

05 专项 16 通过、0 失败。首轮四方向专项 101 通过，首轮联合 849 通过。补入两种混合行顺序后的首次联合 851 通过、0 失败，45.43 秒。集合重叠，不累加。七个生产文件含分支定向覆盖率 88%，其中 views.py 69%。八文件 Ruff、格式、严格 mypy 和 git diff --check 通过。pytest-asyncio 提醒默认事件循环配置将改变，Git 提醒换行转换。

按协调方临时快照 dmsa-m4-review-r4ls0uyp 的 records.jsonl 分 case 和 side 独立建库，TestClient 顺序 POST 原请求，core_02、core_03、full 每组 V2 54 次与已见 confirmation 18 次 Search，共 216 次。逐条比较返回项正文末行，均与 17:20 退化快照一致。未重新计分。当时待恢复 cf-state-dependent-chain 的政策取消信息、cf-sets-crowded-budget-v2-noise 与 cf-sets-crowded-budget-v2-scope 的住宿答案、cf-confirm-pet-name 和 cf-confirm-passport-renewal 的合法命中。复测须保留 gap-then-support、two-hobbies 改善和无答案边界。

## 实现

- coding/schema.py、storage_write.py 在开库迁移补来源绑定与条件表，Add 同事务写版本和摘要，清除同步删除。配置、默认开关与对外协议不变。
- coding/search_flow.py、retrieval.py、read_frame.py 串联 01 条件判断、05 授权、02 一次补查、04 定位与 03 装包。只核验实际访问 ID，每批上限 400。额外来源按原分区继续核验。显式空集拒绝。merge_fact_hits 不得添加未装包条目。末端复验回执、前提、条数、含头和说明及分隔符的整段字符与估算 token，并再查权限和代次。
- coding/source_choices.py 比对绑定、版本、请求、原件、坐标和同原件分片。kernel/views.py 对专项事实结果核查来源链和交付预算。tests/test_m4_05.py 为本轮 05 测试。未修改 02、03、04 独占模块和 06 材料。

## 复现和实测

| 路径 | 旧表现 | 修复后 |
|---|---|---|
| HTTP 三片，top_k=1 | [198,395) 漏掉两端限定 | [192,400) 同时保留北京四月、650 元、培训除外。04 单开、03+04、全开，重启及重复 Add 保持一致 |
| HTTP 仅 02，默认候选宽度 240，32 个附件 | 190/128 返回 d4 无关附件 | 190/128、320/128、190/256 均空。320/256 返回完整更正。正文 111 字，含 request、session、message、chars、role、outcome 和 symbol=R7 的头后共 255 字符、138 估算 token。短更正能返回 650 元 |
| 04 交接时两项 689 字旧回归 | 保留全文 | 03 修复跨节检查，原两条 test_span_wiring 断言纳入联合复跑。早期短片阈值、纯指针无锚点漏返由 05 核准单片保留解决 |
| SDK 红松截止日期 | 一条也漏返，首召、授权、02 均 1，03 装包 0 | 03 修中文数字日期。1、101、501 片四档断言完整命中。无需 source_bindings 条件放宽 |
| SDK 同片健身卡过期与差旅修订 | 04 开启时连有效行一起丢弃 | 05 核准整片后，重算闸门与装包行、原文区间完全一致才沿用改写。正反顺序都只交付有效行，摘要错误时拒绝 |
| 新库第二次绑定注入异常 | 01 懒建表隐式提交，第一行残留 | 开库建表。回滚后及重开后检查 requests、messages、chunks、scope_epochs、scope_claims、scope_overrides、source_bindings 全空。解除故障后原请求重投与重试均为版本 1、共两条绑定 |
| 旧库模拟 | 原库缺绑定表 | 重开只建表，旧消息和重试均不自证跨片。关新开关可读原路径。清除后旧内容不可见，再投版本递增 |

内部注入另查空授权、稠密越权、补入首轮外的授权原件、删前提、合并篡改、末片撤权、检索中清除。事实撤权经 HTTP 检索，库内撤权动作由测试注入。日期与已知版本使用 SDK。01×05 原姓名、逐字恢复、限期和同条互斥住址断言均保留。

## 计时

原整分区枚举版本在协调复核的 501 片上仅 02 约 7.76 ms、全开约 8.91 ms。改为实际候选和新增依赖核验。单机 SDK，dense_weight=0、neighbor_window=0、top_k=1，先断言唯一命中完整正文，再测 15 次，每次计时后先验正文才记样，丢弃前两次取中位。单次对照受其他进程影响，不作生产服务承诺。

| 片数 | 全关 ms | 仅 04 ms | 仅 02 ms | 全开 ms |
|---|---:|---:|---:|---:|
| 101 | 0.565 | 0.752 | 0.994 | 1.695 |
| 501 | 0.643 | 0.935 | 1.114 | 1.796 |

使用 test_deadline_normal_recall 的红松票据正文、查询和蓝鲸干扰材料。计时用默认切片参数，直接调用 mem.search，不注入测试替身。此计时在混合行补丁之前，未在第二次交接后重测。

## 复跑命令

从 hermetic-dmsa 运行。覆盖率文件使用独立 GUID。仅为定向覆盖，未执行全仓门槛。

```powershell
$env:PYTHONPATH=(Resolve-Path src).Path
$env:PYTHONUTF8='1'
$env:COVERAGE_FILE=Join-Path $env:TEMP ('joint05-'+[guid]::NewGuid())
$py='.venv/Scripts/python.exe'
$f=@('src/dmsa/memory/coding/schema.py','src/dmsa/memory/coding/storage_write.py','src/dmsa/memory/coding/search_flow.py','src/dmsa/memory/coding/retrieval.py','src/dmsa/memory/coding/read_frame.py','src/dmsa/memory/coding/source_choices.py','src/dmsa/memory/kernel/views.py','tests/test_m4_05.py')
$cases=(Get-ChildItem tests/test_m4_*.py,tests/test_scope*.py,tests/test_claim*.py,tests/test_support*.py,tests/test_recheck*.py,tests/test_sets*.py,tests/test_span*.py,tests/test_source_span.py,tests/test_joint_01_05.py,tests/test_fact_temporal_replay.py,tests/test_coding_memory_dense.py,tests/test_coding_memory.py,tests/test_coding_memory_retrieval.py,tests/test_fact_supersede.py,tests/test_fact_support.py,tests/test_memory_governance.py,tests/test_evidence_sets.py,tests/test_evidence_render.py,tests/test_evidence_expansion.py).FullName
& $py -B -m coverage run --branch -m pytest -q -o addopts= -p no:cacheprovider --tb=line @cases
if ($LASTEXITCODE) { throw 'pytest failed' }
& $py -B -m coverage report --fail-under=80 $f[0..6]
& $py -B -m pytest -q -o addopts= -p no:cacheprovider (Get-ChildItem tests/test_m4_*.py).FullName
.venv/Scripts/ruff.exe check --no-cache @f
.venv/Scripts/ruff.exe format --check --no-cache @f
.venv/Scripts/mypy.exe --strict --cache-dir=nul --follow-imports=silent @f
git diff --check -- @f
```

## 限制和回退

关闭 recheck、source_span、evidence_sets 即恢复默认通用读法，失去对应保护。保留新增表，旧记录不追造绑定。源码回退只逆向本轮 05 文件差异，先解除共享调用依赖，保留并行工作与开库原子建表修复。不能用旧备份复活已清除内容。未实测旧二进制降级、生产库、多进程极限、媒体、真实向量或大模型、封存题和 06 独立计分。补查内部截止为 1 秒，未作为整个 Search 的 SLA。整片权限或版本不明、跨片有改写时可能少返。