# 项目状态：H 轮开发回归完成，正式验收仍暂停

2026-12-17 核实。五项实验策略默认均为 0，06 独立评测。F2 正式成绩、金标和归档不变。
- 横向评测控制台已接入命名切片、HTTP 与本地记忆项目、逐题重试及 SSE 对比。双系统 Mock HTTP 验证使用合成数据，未产生真实项目榜单，原实验口径保持不变。见[横评接口](../docs/api/api-reference.md)。

开发题、独立题和公开专项口径见 [读者版](../docs/evaluation/progress.md)。
- [F2 验收及诊断](development/2026-12-14-memory/repair-1216f2/README.md)已完成。五项全开从上版 20/120 到 19/120，同版核心 45/120。加 02 或 03 各有 42/66 个必答点由正确转空。历史查询有依据时核心和全开均为 0/20。
- [H 轮联合回归 J9](development/2026-12-16-memory-followup/joint-j9.md)已核对八种配置。已见题上，01+05 通过 90/120 对，全开 95/120 对。原先 02、03 共同误删的 42 点全部恢复。全开还有 43 个必答点留空，连续更正占 23 个。历史必答 12/20，历史空档 20/20。未做独立新题验收。
- [早期专项试验](development/2026-12-16-memory-followup/report.md)保留了双通知、撤权和曾撤回的历史入口记录。各次回放只对应各自版本。
- D 题因标注争议停用。[E 独立报告](development/2026-12-14-memory/repair-1216e/acceptance/formal/report.md)两版全开均 10/120，后续仅供回归。
- [M5 验收与后续工作](development/2026-12-14-memory/plan-1215/m5/README.md)记录独立题、公开反例、隔离补丁及计时。该轮分数只对应当时的快照。
- [前三轮修复与交接](development/2026-12-14-memory/repair-1216c/README.md)已完成 A、B、C 三批独立验收。C 批 120 对中全开从 15 提到 39，低于同版核心的 43。两版核心共同答对的 100 个必答点中，分别加 02 或 03 后变空由 31 降至 15，仍有 6 个新增漏答。权限移交等 7 类整对未通过。
- [M4 联合开发](development/2026-12-14-memory/plan-1215/m4-coordination.md)按已见开发题解释。冻结预算题保留失败。
- 12 月 17 日新增 [01.1 项目状态](../docs/algorithms/task-state.md)、[07 字段共识](../docs/algorithms/certain-fields.md)和[03.1 离线协同贡献](../docs/algorithms/pair-utility.md)。仅按请求或离线试用。日期传递、签署窗口和成功归因已调整。见[开发回归与限制](development/2026-12-17-agent-state/report.md)。未做新题验收。
- [08 来源追踪与 09 增量重算](development/2026-12-17-lineage/report.md)已接入显式项目状态读取，三轮模拟预订共 198 次与重建逐项相同。未验证真实来源独立性或线上延迟。

[下一步](ROADMAP.md) · [完整索引](INDEX.md)
