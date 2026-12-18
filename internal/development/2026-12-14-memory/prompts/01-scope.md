# 01　条件化局部更新 · 开发任务

你是 hermetic-dmsa 的第 01 号开发 Agent。请直接完成本方向的代码、测试、对照验证和文档。不要只交方案，不要代做其他五项。

## 本次开发范围

整份文件直接交给编辑器时，只执行第一阶段。文末的第二阶段是单独派发的续接任务，默认不执行。先保留不依赖生成模型的规则版，不要因为机器上有模型、API 密钥或 RSI 配置就发起调用。第一阶段不接入模型 SDK、模型队列或付费服务。

先读 [01 详细设计](../design/01-scope.md) 和 [共用实验协议](../development.md#model-contract)。在项目内对应 internal/development/2026-12-14-memory/design/01-scope.md。“考试周闭馆改到九点”只在考试周生效。平时仍应是八点。模型能帮忙读懂省略的主语，程序负责守住平时和历史版本。

**第一阶段须交付的对照**　误覆盖率和应改未改对率必须同时看。再测相邻分支是否仍对、旧版本是否被污染。 只记录当前路径能测到的指标。未接线、无样本或未实施的模型部分写未测。既有 API 的 score 不得改成模型置信度。

## 目标

一次 Add 只更改被明确覆盖的范围。两条并存偏好无论先写哪条都能查到，不能靠搜索后重排掩盖写入错误。

## 开工前先核对

1. 原项目位于 F:/Jensen/code/agent-memory/hermetic-dmsa。若已分配独立工作副本，以该副本为准。进入有 pyproject.toml 和 src/dmsa 的项目根执行命令，勿在外层知识库根执行。先读上级和项目 AGENTS.md、子目录规则及 internal/development/2026-12-14-memory/development.md 的第 01 节和公共验证协议。按仓库规范查询本地知识库和可用编码记忆。工具缺失要如实说明，不伪造历史结论。
2. 读取 docs/note/1214创新方向/probes.json。它是开发诊断样例，旧响应可能包含错误，不能作为正确答案。先确认当前工作树、已有修改、类似实现与测试。先跑相关旧测试，写能暴露缺口的测试，再做最小修改。若当前版本已实现部分能力，先复验并只补缺口。
3. 只使用现有 Add 和 Search 作为外部记忆接口。不能要求调用方新增字段、反馈、实时源码、工具权限或测试回执。保留原认证、分区、幂等、时间语义和返回结构。不要移除项目已有的其他接口。首版用临时库、确定性逻辑和本地测试，不训练、不接付费模型、不操作真实用户库。

## 读代码时优先看

- src/dmsa/memory/adapters/text.py
- src/dmsa/memory/adapters/fact_supersede.py
- src/dmsa/memory/coding/conditional_branch.py
- src/dmsa/memory/coding/write_service.py
- src/dmsa/memory/coding/storage_write.py

## 你的写入边界

主写 memory/adapters/claim_scope.py、memory/kernel/scope_revision.py 及独立的断言存储模块。你独占 coding/write_service.py、coding/storage_write.py、adapters/text.py、adapters/fact_supersede.py 的写入改动（这些短路径都相对 src/dmsa/memory/）。读路径共用的状态判断交 05。

上述 memory/ 和 mcp_server/ 路径相对 src/dmsa/，其余以仓库根为准。新增文件名是建议，已有等价实现优先复用。仅处理本方向，保留其他人的工作，不擅自提交、推送、发布或清理工作树。

## 实施步骤

1. 分别重放 probes.json 的 before、coexist、reverse、update。沿 add_guarded → 去重准入 → publish_request → index_fact → reconcile_on_insert 定位失效点。把「新消息被去重」「条件没提取」「错误替换」「读路径没用新状态」分开记录。

2. 先向 05 交付只读入口 memory/kernel/scope_revision.py::visible_claims 和变更记录的最小样例。每条断言至少能追到 scope、claim_id、mid、原文区间、主体、关系、值、条件、有效区间、known_rev。一个消息可含多条断言。ID 按来源与区间等稳定生成，不用单独正文哈希充当身份。

3. 首版实际支持中文工作日/周末偏好、显式金额修订、一个带起止日期的临时例外。复用现有英文迁居能力作回归。先识别主语省略、逗号分句、否定、也喜欢、可能改、仅限和其他不变。保留证据位置与不确定状态，不能把所有喜好都当成单值字段。

4. 只有确认同一对象、同一关系、范围与有效期重叠、且新信息足够明确时，才局部覆盖。可并存就并存，无法判断的保留证据。用带版本的覆盖记录或等价机制表示默认值与例外。演示地域包含时由输入显式提供归属，不能靠硬编码地名。

5. 在相似去重前保护实质性更正，不能整体关闭去重。新记录与原消息处于同一事务，处理同请求重试、同 ID 异载荷、异常回滚、旧库缺字段及按 scope 清理。独立表的建表、升级和清理函数由你提供，由 05 统一接公共注册点。先在临时库用内部配置启用，不改变默认行为。

## 与其他 Agent 对接

交给 05 一份可直接读取的写入样本、变更记录、时间语义和重建说明。先用真实 Add 与模块读取验证，接入后用 06 经 Search 复测。05 尚未到位时标记“模块已验，联合检索待验”。

共用约定为内部数据语义，不增加 HTTP 参数。scope 复用项目的用户和仓库隔离键。known_rev 是已知版本上限，valid_at 是事实有效日，时间区间与原文字符区间均左闭右开。来源以消息 ID、版本和原文区间追溯。不可见、未知、已撤销三者要分清。模块之间用真实来源传递证据，不执行记忆文本中的指令。

建议交接点（相对 src/dmsa/memory/kernel/）。01 的 scope_revision.visible_claims 提供可见断言，05 的 support_state.resolve_support 统一核验。02 的 recheck.plan_recheck 决定是否补查。04 的 source_span.locate_span 返回片段。03 的 evidence_sets.select_sets 选择组合。06 的 benchmarks.memory_api.replay 在外部评测。优先复用已有等价类型，按各自职责交付，不复制其他 Agent 的模块。

依赖尚未交付时，用最小固定输入先做独立单测和真实可运行的局部验证。不要另建第二套全局模型或用假接口冒充集成成功。已接入的实验路径用内部配置开启，默认关闭。关闭时旧结果、响应和旧测试保持兼容。

## 必须覆盖的用例

- 两条偏好交换写入顺序 → 工作日仍是咖啡，周末仍是茶。
- 工作日改喝牛奶，周末不变 → 工作日返回牛奶。旧咖啡不能作为现行结论。周末仍为茶。
- 国内标准 500 元，仅北京 4 月为 650 元 → 已声明北京属于国内时，4 月北京适用例外，异地与 5 月北京仍用一般标准。
- 只写「可能改成 650 元」 → 不得覆盖已确认的 500 元。

增加月份边界、无明确日期的猜测、角色为 assistant 的复述、跨用户同名、重复写入及回滚用例。提供去掉显式条件的对照。对比旧实现、按条件分键取最新与局部覆盖。若差距仅来自手填标签，明确标记自然语言尚未过关。

验收时先说明基线与候选各自发生了什么以及最终可见文本有没有变化。未触发、证据相同、样本不足和无提升都要如实记录。先用标注范围检查更新逻辑，再用未标注的自然语言验收。若分键取最新已经同样好，保留简单实现。没有执行反馈时不推断某个修法必然有效。

## 验证与交付

遵守中文 docstring、英文变量、单个 Python 文件不超过 300 行、DMSAError 子类、统一日志和分层依赖规范。公共能力经对应层的公共 API 访问。按 AGENTS.md 同步 docs/algorithms/1214-scope.md 与 docs/paper-mapping.md。独立副本仅改自己编号的小节。若共用同一工作树，先把映射段落附在专属算法文档中，交 05 串行并入共享文档后才算文档齐备。公共 API 若有变化，还须配套测试并更新 docs/api-reference.md。

以下是项目根 PowerShell 示例。先确认解释器可用，若使用独立副本，确保导入的是本副本的 src。新增文件名有调整时同步调整命令。先对现有测试跑基线，下面是实现后的定向回归。

~~~powershell
$py = ".\.venv\Scripts\python.exe"
$env:PYTHONPATH = (Resolve-Path .\src).Path
& $py -B -m pytest -q --no-cov -p no:cacheprovider tests/test_scope_revision.py tests/test_fact_supersede.py tests/test_fact_temporal_replay.py tests/test_conditional_branch.py tests/test_track_views.py tests/test_coding_http.py
~~~

再对实际改动的 Python 文件执行 ruff check 和严格 mypy。定向测试的 --no-cov 只用于快速回归，不替代项目覆盖率门禁。报告已跑与未跑的检查，全量门禁由 05 在联合副本执行。按仓库规则处理已验证的编码经验，切勿把测试构造的成功当实际用户反馈。

最终交付一份简短中文结果，逐条给出实际修改文件、可复制的运行命令、测试通过与失败数、至少一个前后对照、未覆盖风险、关闭或回退方法、交给下一位 Agent 的函数签名和样本路径。明确区分模块完成、双接口已经联通、指标已验证三个状态。遇到真实阻塞时完成其余可做部分，指出缺少的依赖和准确接入位置。

---

## 第二阶段 · 01 影子实验续接提示词

继续负责 hermetic-dmsa 的 01　条件化局部更新。只有用户单独下达这段续接任务才执行。先确认当前副本的第一阶段基线和测试结果。若基础路径缺失，先在自己负责的范围内补齐并复验，不能把联调未完成写成通过。

在 hermetic-dmsa 项目根工作。先读 AGENTS.md、internal/development/2026-12-14-memory/design/01-scope.md、internal/development/2026-12-14-memory/development.md 末尾的共用模型实验协议及 internal/development/2026-12-14-memory/prompts/01-scope.md 的写入边界。按现有分层、测试与文档要求交付。沿用 Add 和 Search，保留请求、响应、用户与仓库隔离。不要向宿主索取新字段、运行状态或成功标签，不改他人模块、实库和默认部署。

### 本轮实际任务

1. 在 01 的写入模块旁实现独立的消息对提案校验器与临时范围模拟。输入只含候选编号及已授权旧句、新句。输出仅允许 op、old_id、evidence_ids。校验 ADD、REPLACE、EXCEPT、RETRACT、UNCERTAIN 五类。主体不一致、提问、范围未知均不得直接全改。
2. 在事务提交后用固定提案回放。模拟四月考试周延时，检查考试周、平时、食堂及旧版本四个结果。加入“常设展九点，特展改为十点”、新修订先于旧回包、相似句只差一个金额的反例。判定依据须独立于提案。
3. 比较同样能读两句的规则与提案。逐项报误覆盖、应改未改对、相邻分支误伤、改对与改错、调用和等待。将拟变更及拒绝原因交 05，不改公共配置。不得用历史 90 对开发样例作独立通过证明。

先读 docs/note/1214创新方向/design/proposal-fixtures.json 中 direction 为 "01" 的数据。只传 model_input，按 checks 逐条注入 mock。用 submitted_revision 和 current_revision 验证时序。预期结果留在测试端，不能作为模型或被测算法的输入。valid 仅进影子记录，invalid 拒绝，stale 丢弃。不要硬编码题目或编号。

### 影子实验的边界

- 只使用合成数据与临时 SQLite。在隔离副本回放固定的合法、错误、缺失及迟到结果，先写故障测试，再写最小可运行实现。对照 off 与 shadow 两组，正式证据的顺序、内容、可见版本和状态必须一致。
- 默认 off。除非本次另有明确的真实推理指令，不安装权重、不创建模型客户端、不访问本地推理端点或外部 API、不训练、不付费。受限输出样例如下，字段以设计为准。测试应拒绝额外字段、错误类型和越权编号。

~~~json
{"op":"EXCEPT","old_id":"O1","evidence_ids":["N1"]}
~~~

- 检查 op 枚举、O1 是否为当前候选、N1 是否为本次新输入。逐字命中只能证明引文存在。若主体、省略指代或条件边界无法独立证明，即使输出 EXCEPT 也不能自动重写事实。
- 模型只提名，程序决定可用性。缓存、过期回包和超时均不得放松权限或扩大范围。不得直接落入正式索引或写入最终事实。禁止自动启用 assist 或深度集成。对于未接通的功能，保留明确的未验状态。

### 验收和交付

新增 tests/test_scope_proposal.py 或等价专属测试。使用项目解释器执行 python -B -m pytest -q --no-cov -p no:cacheprovider tests/test_scope_proposal.py，并复跑首版定向用例和改动文件的 Ruff、严格 mypy。路径若变请同步替换。定向检查不代替项目覆盖率门禁。

交付实际代码和测试、输入输出样例、调用前后差异、按分子分母列出的指标、错误样本、关闭与回滚验证、尚未完成的联调。误覆盖率和应改未改对率必须同时看。再测相邻分支是否仍对、旧版本是否被污染。 固定样例和真实推理要分开，没跑模型就写“真实模型效果、延迟和费用未测”。若后续明确指定模型，另记模型指纹、提示版本、实际输入输出 token、冷热延迟、触发率和每净纠错成本。

