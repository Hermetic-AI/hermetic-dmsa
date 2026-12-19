# 研发资料索引：当前状态与历史批次

[当前状态](STATUS.md) · [下一步](ROADMAP.md) · [存放规则](AGENTS.md) · [公开站维护](../docs/AGENTS.md) · [博客写作](../docs/blog/AGENTS.md)

## 2026 年 12 月记忆研究

[Agent Memory 专栏文献来源与章节映射](research/literature/agent-memory-sources.md)按文献标识汇总精读笔记与公开研究。

[用户提出的三项研究构想：条件化局部更新](research/proposals/2026-12-18-conditional-memory.md)记录语义条件提取、通用与领域自适应字段、跨场景记忆变更。提出人、方案推演和验证依据分列。

[记忆项目连接检查设计](development/2026-12-18-system-health/design.md)（核心功能已实现）说明跨页复用、后台完整测试、自动轻量检查和评测向导的共用规则。

[DMSA 检索优化方案](development/2026-12-18-retrieval/next-retrieval.md)记录 18 问临时库诊断和下一轮分词、时间排序、无依据处理的验证方案，尚未修改默认策略。

差旅横评见 [12 月 18 日开关与检索核查](development/2026-12-18-retrieval/report.md)和[检索与评测优化提案](development/2026-12-18-retrieval/plan.md)。[横评实施与本机验收](development/2026-12-18-retrieval/acceptance.md)记录新项目配置、三题回归、抽取对照及性能结果，产品默认策略保持不变。

当前见 [F2 联合验收](development/2026-12-14-memory/repair-1216f2/README.md)、[H 轮设计](development/2026-12-16-memory-followup/design.md)、[H 轮回归记录](development/2026-12-16-memory-followup/README.md)、[新题验收草案](development/2026-12-16-memory-followup/acceptance.md)和[后续修复安排](ROADMAP.md)。

原 `docs/note/1214创新方向/` 以[完整开发批次](development/2026-12-14-memory/)保存。沿用原层级，以便复查脚本按相对位置读取同批材料。新任务按 [存放规则](AGENTS.md) 建目录。

| 要找的资料 | 入口 |
| --- | --- |
| 总览与原图文讲解 | [六项创新](development/2026-12-14-memory/index.html) · [模型研究](development/2026-12-14-memory/model-study/index.html) |
| 任务、计划、审查 | [总计划](development/2026-12-14-memory/1215创新完善与开发计划.md) · [审查](development/2026-12-14-memory/1215阶段review.md) · [分工](development/2026-12-14-memory/plan-1215/) |
| 设计与提示词 | [六项设计](development/2026-12-14-memory/design/) · [原任务书](development/2026-12-14-memory/prompts/README.md) |
| 研究笔记 | [文献索引](research/literature/README.md) · [论文提纲](research/proposals/paper-outline-1215.md) · [技术方案](research/designs/) |
| 开发与独立验收 | [M4 协调记录](development/2026-12-14-memory/plan-1215/m4-coordination.md) · [M5 复验](development/2026-12-14-memory/plan-1215/m5/README.md) · [复算说明](development/2026-12-14-memory/plan-1215/m5/reproduce.md) |
| 发布和决策 | [发布清单](development/release-checklist.md) · [决策](decisions/) |
| Agent 协作 | [提示词](agents/prompts/) · [流程](agents/workflows/) · [交接模板](agents/templates/) |
| 早期文档 | [历史说明、评测长稿与旧算法](archive/pre-20261216/) · [更早记录](archive/pre-20261216/note/) |
| 迁移备份 | 本机 `backups/20261216-094435/` 下的 `docs-before.zip` 和 `manifest.json`，含迁移前文档、模板和规则。历史原件的链接按当时布局保存，完整回看可在另外的空目录解压。 |

旧批次三个 JSON 仍由原路径提供，清单在 [公开文档规则](../docs/AGENTS.md)。旧脚本、归档页面或输出中的历史路径按原批次解释。
