# AGENTS.md — hermetic-dmsa 项目工作规范

## 项目定位

生产级别 Python 库 + MCP server + 多 Agent 集成包。**不是 demo**。每个 .py 文件 ≤ 300 行。

## 强制规范

- 中文 docstring + 英文变量名
- 严格 mypy + ruff
- 任何超过 300 行的 .py 必须拆分子模块
- 公共 API 改动必须有测试 + 更新 docs/api/api-reference.md
- 错误必须 raise DMSAError 子类，不允许裸 raise
- 禁止 `print()`，统一用 `dmsa.observability.logging`
- 禁止 `import *`
- 禁止从相对路径超过 3 层（`from ...dmsa.foo` 而非 `from ...dmsa.memory.layer import ...`）

## 分层与依赖规则

```
L0 pmd (外部)
L1 dmsa.memory      只能 import L0
L2 dmsa.gradient    只能 import L1, L0
L3 dmsa.toolbp      只能 import L2, L1, L0
L4 dmsa.mcp_server  只能 import L3, L2, L1, L0
L4' dmsa.console    旁路运维层：可 import L1–L4 的公共 API；禁止 import benchmarks.*（非安装包）
L5 integrations/*   只能 import L4（通过 MCP 协议，不直接 import dmsa.*）
```

跨层访问必须经过该层的公共 API（`dmsa/memory/__init__.py` 导出的）。

`dmsa.console`（`dmsa-console`）是本机运维控制台：默认只读、只监听 127.0.0.1，
写操作 / 后台任务 / 模型调用分别由 `--allow-writes` / `--allow-jobs` / `--allow-models`
独立开关控制。评测只能通过白名单子进程模板发起（`sys.executable -m benchmarks.*`，
`shell=False`），控制台自身不 import `benchmarks.*`。前端为零构建零 CDN 的原生 ES Modules，
位于 `src/dmsa/console/static/`。所有评测界面必须展示 `official_score: null · 本地代理指标`。

## 测试

- 测试目录 `tests/`，文件名 `test_<module>.py`
- 每个公共 API 至少 3 个测试：正常路径 / 异常路径 / 边界条件
- 关键算法（`SGAAggregator` / `ToolBPEngine`）含属性测试
- 端到端测试在 `tests/test_end_to_end.py`
- 覆盖率门禁 80%（`pyproject.toml` 配置）

## Codex 编码记忆

- Codex 通过 `dmsa-coding-memory` stdio MCP 连接本项目的 CodingMemory。
- 开始本项目的编码任务前，调用 `dmsa_coding_memory_search` 检索类似缺陷、根因、设计约束和验证经验；把命中内容当作证据，不盲目照搬。
- 任务完成并验证后，调用 `dmsa_coding_memory_record` 写入简洁、可复用的根因、改动与测试结果；不要保存密钥、个人信息或未经验证的猜测。
- `dmsa_coding_memory_status` 可用于确认连接和项目 scope。记忆数据库保存在用户目录，不属于仓库内容。
- 统一 HTTP 模式下，检索返回 `trace_id`。任务验证后，调用新增的
  `dmsa_coding_memory_feedback`，将 trace 与 success/failure 关联；只有明确知道
  检索失败原因时才填 exact_miss/redundancy/missing_context，否则使用 unknown。
  relevant_ids 必须是人工或 Agent 确认相关的来源 ID，禁止伪造标签以通过 RSI 门禁。
  该反馈将触发受回放门禁保护的策略进化。

## 提交

- Conventional Commits：`feat:` / `fix:` / `docs:` / `refactor:` / `test:` / `chore:`
- 中文 commit message 也接受，但必须明确意图
- 重大重构前先开 issue 讨论

## 路径注意事项

- 本目录在 Windows 11 上构建，但必须保证 Linux/macOS 兼容
- 路径用 `pathlib.Path`，不要字符串拼接
- 锁：`threading.RLock`（线程）+ `fcntl` / `msvcrt`（进程）
- 进程间不共享状态（每个 MCP server 进程独立）

## 论文相关

- 任何算法改动同步更新 `docs/evaluation/paper-mapping.md` + `docs/algorithms/*.md`
- 任何破坏性 API 改动先在 GitHub Discussions 讨论
- 论文相关代码优先：算法正确性 > 性能 > 美观

## 技术原理专章

改写技术原理或讲解创新点前，先读 [文档编写规范](internal/rules/文档编写规范.md) 和对应的 [六篇深度讲解原稿](internal/development/2026-12-14-memory/)。本节优先于下方通用标题与博客模板。

- 每个创新点只在一个原理页讲完。主标题采用编号和技术名，下一行加粗英文副标题。先作直白判断，让一个生活故事贯穿整篇，每次只增加一个条件。正文用反问检验直觉，亲手演示朴素方案失败的原因。
- 机制图、难点对照、最新能力与限制、教学原型、Add / Search 全局关系图、相关论文的已有成果、两三个可验证的研究问题和三句递进收束都在本页完成。图表用自包含的内联 SVG 或 HTML，不用字符画。
- 正文零跳转，禁止开发入口、文件路径、命令、参数表与源码链接。开发细节放开发参考。读者无需先读博客、源码或任何其他文章。查最新已验收结果，并分开注明更新中的实现和局部检查。

## 文档管理与持续同步

- 本项目读者文档唯一入口是 [docs/index.md](docs/index.md)，技术科普放 [docs/blog/](docs/blog/index.md)。遵守 [公开文档规则](docs/AGENTS.md) 和 [博客规则](docs/blog/AGENTS.md)。开发计划、过程报告、历史资料、Agent 交接和本地备份统一放 [internal/](internal/INDEX.md)，遵守 [研发资料规则](internal/AGENTS.md)。新实验归 benchmarks/。禁止在 docs/note/ 追加材料或改动冻结依赖。
- 标题只用「主标题：副标题」或「编号 + 核心主题｜辅助说明」。技术概念在前，场景、问题或通俗说明在后。禁提问、场景引入、悬念和情绪词。ELI5 用生活例子讲清直觉，再讲原理、项目实现、失败与验证，代码和用例下沉到折叠区。
- 每次变更源码、策略默认值、评测结论或使用流程，必须在同一任务内核对受影响的指南、算法、博客、研究进展和内部状态。以当前代码和已完成的验证为准。结论冲突要解释，提案、候选和已合入行为分开。不能靠修改摘要跳过实质复核。
- 交付前运行在线和离线严格构建，核对来源、链接、搜索和相关测试。持续预览、单篇确认命令及分工见 [docs/AGENTS.md](docs/AGENTS.md)。
