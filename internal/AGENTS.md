# 研发资料：存放与归档规范

从 [INDEX.md](INDEX.md) 进入，当前状态只维护 [STATUS.md](STATUS.md)，下一步只维护 [ROADMAP.md](ROADMAP.md)。涉及当前公开行为的结论，同步更新 [公开文档](../docs/AGENTS.md)。

- 研究论文整理入 `research/literature/`，研究设想和论文草稿入 `research/proposals/`，跨任务设计入 `research/designs/`。
- 一个任务或里程碑一个 `development/YYYY-MM-DD-topic/`。按需放 `plan.md`、`design.md`、`assignments.md`、`report.md`、`acceptance.md`、`handoff.md`。Agent 的过程记录、交接和临时决策跟随任务，不散放根目录。跨阶段生效的决定用 `decisions/YYYY-MM-DD-topic.md` 保存背景、选项、决定、影响和替代关系。
- 可复用提示词、流程和模板分别入 `agents/prompts/`、`agents/workflows/`、`agents/templates/`。本机临时记录用已忽略的 `agents/local/`。不得写入密钥或用户原文。目录隔离只控制网站收录，不提供 Git 访问控制。
- 已淘汰说明、历史报告及失效 HTML 移入 `archive/<批次>/`。历史资料保留当时的结论和日期。迁移前先在 `backups/YYYYMMDD-HHMMSS/` 建压缩快照和相对路径 SHA-256 清单，核对完整性后再移动。备份不入 Git。
- 新实验、运行器和结果归 `../benchmarks/`。冻结输入、评分规则、旧批次证据和一次性题不因文档调整而重写或重跑。历史批次的脚本、原始汇总和相对链接结组保存。需要改路径先核查依赖与摘要。
- 本目录不参与导航、搜索、离线包或发布。公开站只接收可核实、经脱敏的结论，具体规则见 [博客规范](../docs/blog/AGENTS.md)。
