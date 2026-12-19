# 记忆评测：本地回归与结果复核

## 条件化局部更新｜独立子实验

在横评项目中打开「条件化局部更新」，再分别选择以下实验。默认全关，关闭主开关会清空三个子项。它们仅处理当题可见的用户原文，需要本机评测模型 Qwen3 8B 和控制台模型权限。

| 子项 | 运行效果 |
| --- | --- |
| 01.1 语义条件提取 | 扫描和绑定，记录事实数、关联数和疑点，不改变回答上下文 |
| 01.2 领域自适应条件表示 | 仅提名时记录候选。选择排序时按问题与字段名、主体和值重合的双字数调整已召回原件的顺序，分数相同保留原顺序。P0 按主体、适用范围和明确失效信息降权，两个不同字段短语命中才提升。P0 + P1 先从已绑定字段找出最多四条匹配原句，经同一检索器回查并核对来源，再合并去重、排序和截断。选择 P0 + P1 + P2 时，仅对已交付候选计算替换和临时覆盖，查看 conditions.revisions 中的新旧来源、隐藏位置与原因。P0 + P1 + P3 使用同一候选池改做语义判断，查看 conditions.semantic_revision 的意图、逐条状态、条件和隐藏来源。上述模式不需要启用 01.3 提案开关，不改写历史。需要关闭其他精排和多证据组合 |
| 01.3 跨场景记忆修订 | 生成修订提案，记录操作、对象与属性，不提交变更 |

逐题查看实际配置中的 conditions。候选为空或校验失败会保留原顺序，须单独核对拒绝数和实际改变顺序的比例。每题独立建库，不自动批准字段。该对照只检验候选排序，不能衡量长期字段演化或正式修订的效果。

第一次验证可以用一对几乎一样的行程。把客户拜访改为培训，其他条件不变，检查返回的原文有没有保留“培训除外”。[反事实评测](../blog/innovations/06-eval.md)解释成对判分，[M5 研究进展](progress.md)提供已完成的独立复验结果。

### P6 多领域专项评测

固定每题的原件集合，分别执行 P2 和 P3，隔离召回器的影响。P2 使用人工给定的字段名、粗粒度主体及原件值，P3 只读问题和有序原件。答题模型只接收筛选后的原文。两组证据相同时只生成一次答案。

P6 第一版有 60 道中文合成开发题，涉及 11 个领域，包含 18 道三至四条消息的多步题。媒体材料是文本转写。标注包括应保留的来源、最后一条的意图和短答案。证据严格匹配、漏证据、多余证据和短答分别统计。短答不是旧差旅题的 F1，不能直接比较。

在项目根目录运行 `python -m benchmarks.p6.run`，完成后依次运行 `python -m benchmarks.p6.control` 和 `python -m benchmarks.p6.report`。额外的全留组使用相同的短答协议，检查改进是否仅仅来自保留全部原文。产物位于 `benchmarks/results/p6-v1/`。运行器按题保存并校验题集、模型和协议摘要，已有完整记录时不会重复调用模型。修改题目或协议时应另存版本，保留原始结果。

### P3.2 和 P3.3 配对回放

在 01.2 子开关选择条件表达式编译，或选择同时开启修订关系验证。两种模式均继承 P0、P1 和 P3。审计字段 `program` 记录逐条条件及三值结果，`graph` 记录候选关系的通过与拒绝依据，`final_hidden` 记录本次最终隐藏的来源。

已有完整的 P6 第一版结果时，运行 `python -m benchmarks.p6.refine`，完成后运行 `python -m benchmarks.p6.refine_report`。输出在 `benchmarks/results/p6-compiled/`。按原题逐条复用冻结的 P3 审计；同题原件及顺序相同时复用短答，只为新输入调用原模型。记录中的毫秒耗时只覆盖程序判断。

### P3.4 与 P3.5 六组回放

在 01.2 选择领域自适应条件编译器或多层条件覆盖关系图。两者使用同一字段提取契约，后者再按条件包含关系合并当前值。查看 `domain_events` 中的来源校验、`registry` 中的临时类型、`fields` 中的比较结果和 `layers` 中的关系与冲突。

保留先前 P6 结果，依次执行 `python -m benchmarks.p6.domain_inputs`、`python -m benchmarks.p6.domain_replay`、`python -m benchmarks.p6.domain_report`。首轮结果保留在 `benchmarks/results/p6-domain/`。当前版本将复测记录和报告写入该目录的 `checked/`，共享提取存放在上级目录的 `inputs.jsonl`。第一次调用会增加一次本地模型提取，回放校验新旧题集、模型及执行版本。相同题目与原件顺序复用先前短答。

### P6.1 独立复杂场景

2026 年 12 月 19 日的新批次包含 40 段历史、310 条原件、120 道中文短答题。先冻结六组选择逻辑和本机模型，再编写新题。每段历史对应三种不同的查询与直接证据集合。新题未用于本轮调参，题面与标注仍由同一开发助手编写，没有经过外部盲审。

| 主场景 | 历史数 | 题数 | 考察重点 |
| --- | ---: | ---: | --- |
| 逐层收窄 | 12 | 36 | 不含默认层，三、四、五层各 12 题，包含边界值和到期回退 |
| 交叉条件 | 10 | 30 | 多条规则同时适用时区分交集、例外和旁支 |
| 多人撤回 | 8 | 24 | 报名、退出、换组、恢复与角色变化 |
| 长历史 | 10 | 30 | 每段 9 至 30 条，包含更正、无效消息、撤销及跨对象干扰 |

在项目根目录运行 `python -m benchmarks.p61.run`，全部完成后运行 `python -m benchmarks.p61.report`。运行器按题保存断点，核对源文件、题面和模型摘要。结果位于 `benchmarks/results/p61-v1/`。同一问题下，只有来源编号和顺序均相同时才复用短答。

六组都看到完整的有序原件。P2 沿用预填的粗粒度主体、属性和逐条取值，P3 以后从原文做判断。P3 超过 12 条跳过语义提取，P3.4 超过 6 条跳过新增字段提取，P3.5 也无法在这些题上新增覆盖边。总分保留回退题，另按输入长度分层。分数考察交付视图与短答，不代表全库召回能力。

证据全对要求交付来源与直接回答问题的标注集合相等，多留一条背景信息也会失分。短答忽略空白、大小写和列表顺序。除题级结果外，报告还统计三问全对的历史数，并以历史为单位做配对重采样，避免把同一段历史的三问当成独立样本。

### P7.1 与 P7.2｜八组同题回放

先完成上一节的六组测量并保留逐题断点。使用同一个本机模型，依次运行以下命令。

```bash
python -m benchmarks.p7.build
python -m benchmarks.p7.run
python -m benchmarks.p7.report
```

第一步按历史建索引，第二步使用原来的模型提案重跑六组选择器，检查交付顺序，再对两个新版共用一次查询判断。第三步离线复算，在 `benchmarks/results/p61-p7-v1/` 生成八组对照页和逐题表。仅同题且来源顺序完全相同时复用旧短答。旧版错例已经用于设计新版，本轮只衡量回归表现。

## 01.1 语义条件提取｜本地短段试验

在项目虚拟环境中使用已安装的 httpx、本机 Ollama 和已下载的 Qwen3 8B。第一条命令只测一段，第二条先预热再运行 12 段合成开发题。可用 `--model` 指定支持结构化输出的本地模型。

```powershell
python -m benchmarks.semantic_conditions --text "华东住宿上限改为650元。仅限四月的现场工程师。"
python -m benchmarks.semantic_conditions --out benchmarks/results/scope-011/report.json
```

本地客户端向回环地址发两次请求，关闭思考，温度为 0，种子为 42，上下文 4096，最多生成 512 个 token。每条输入限 1 至 1200 个字符，长材料需先按语义分段。跨段引用仍需人工核对。输出含原文，使用自有材料时注意文件保存位置。

先看 `scanned` 的候选，再看 `links` 中的事实、条件和关系。字符位置从 0 开始，含起点、不含终点。引文重复、模型两次摘录不一致或条件未决会出现在 `issues` 中。没有告警也不能证明适用范围完整。结果只供诊断，不接入 Add 或 Search。

开发题的 `scan_missed` 统计独立扫描未覆盖的目标短语，`binding_missed` 统计缺少预期事实、条件和关系组合的数量。两者按包含目标文本评分。对应的 `scan_exact` 和 `binding_exact` 还要求条件边界完全一致。只核对指定目标，不扣多提项。每千段秒数按预热后总秒数除以段数再乘 1000。

### 专用抽取模型同题对照

独立环境中安装 PP-UIE 的 PaddlePaddle、PaddleNLP、psutil，或 GLiNER 的 PyTorch CPU、gliner2、psutil。将 GLiNER 2.5 Multi 的完整模型文件放到指定本地模型目录后，在项目目录运行：

```powershell
python -m benchmarks.scope_specialists --model pp05 --out benchmarks/results/scope-011/pp05.json
python -m benchmarks.scope_specialists --model pp15 --out benchmarks/results/scope-011/pp15.json
python -m benchmarks.scope_specialists --model gliner --out benchmarks/results/scope-011/gliner.json
```

在各自环境分别执行。三个模型读同一组 12 条开发题，只请求“时间、地点、适用对象”三个标签。PP-UIE 使用 CPU FP32、批量 3、输出最多 24 token。GLiNER 使用 CPU 默认设置。先预热一次，再逐条记录输出和耗时。进程峰值是 Windows 整个进程的峰值工作集，包含框架和初始化，不等于模型权重体积。其他系统未提供这一字段时返回空值。每条记录还会写入临时结果文件，最后保存完整结果。

对每个指定目标，只要输出包含目标且输出本身能在原文中找到，就记为覆盖。多出的输出另列数量，其中可能是无目标的提示或其他正确实体，不直接当作错误率。该检查不评价类别、事实归属、否定方向和完整性。两种模型返回的候选不同，不能拿该覆盖数与 Qwen 的绑定得分直接比较。

### 复杂条件与归属检查

本地另设 24 条中文短文，分别考查跨句归属、排除、未决、代码环境、垂直业务和无条件事实，每类 4 条。人工为每个重点条件标出所属事实和关系。各组系统读取相同原文，标注不传给模型。输入与评分规则在试验前固定，属于开发样本，没有经过双人标注或独立留出验收。

```powershell
python -m benchmarks.scope_complex_run --model qwen8 --out benchmarks/results/scope-011/complex-qwen8.json
python -m benchmarks.scope_complex_run --model pp05 --out benchmarks/results/scope-011/complex-pp05.json
python -m benchmarks.scope_complex_run --model pp15 --out benchmarks/results/scope-011/complex-pp15.json
python -m benchmarks.scope_complex_run --model gliner --out benchmarks/results/scope-011/complex-gliner.json
python -m benchmarks.scope_complex_score benchmarks/results/scope-011/complex-qwen8.json --output benchmarks/results/scope-011/score-qwen8.json
```

添加 `--dataset long` 可运行另一组四段较长材料。为 GLiNER 指定 `--model gliner_multi` 可使用六个附带说明的标签。该组标签在查看单标签结果后设计，属于开发调试。

每条输入分别运行条件抽取与归属抽取。PP-UIE 使用“适用条件”提取条件，再以“事实”到“适用条件、排除条件、待确认条件”抽取关系。GLiNER 采用相同关系标签。Qwen3 8B 使用原有双路扫描与绑定。每个模型从本地对应环境运行，逐题写入结果，失败计数。CPU 专用模型按 4 线程配置，Qwen 使用本机 Ollama。用其他模型时，记录实际设备和参数。

条件按原文精确匹配计分。另算包含目标的宽松覆盖，一段输出最多匹配一个目标，避免整句命中多个条件。非原文输出单独计数。绑定必须同时符合事实、条件和关系，且一条关联最多命中一项。没有条件的四条另统计是否产生候选或关联。

模型返回而标注未覆盖的内容需要逐条复核，不能全部当作误提。重点条件标注不是全文实体的完整标注，也没有双人交叉审核。条件识别、关系归属和实际记忆更新应分别评估。

## 两份记忆的协同贡献

在项目目录执行 `python -m benchmarks.pair_utility`。示例新建临时库，写入原通知、改期和邻近项目，按项目状态读取两份依据，用固定核对器检查日期和前提。结果只供本地诊断，`official_score` 为空。

有真实对照记录时，用 `python -m benchmarks.pair_utility train.jsonl --holdout holdout.jsonl`。每行对应同一任务、同一读者、相同预算的四次独立判分。重置环境，保持工具权限和打分方式不变。输入示例只演示格式。

```json
{"task":"t1","reader":"v1","a":"day","b":"rule","budget":128,"empty":false,"only_a":false,"only_b":false,"both":true}
```

四项分别代表空手、只用甲、只用乙、两者合用，必须是布尔值。每个读者、有序来源对和预算单独估计。组内重复任务、缺臂和训练与留出任务重叠均拒绝。来源标识应包含分区和版本。同一读者标识应绑定固定的模型、提示和评分方式。

交互均值按“合用 − 仅甲 − 仅乙 + 空手”计算。单条或空手成功但合用失败时标记 `review`。其他情况下至少三道不同题且至少两道仅合用才成功时标记 `candidate`，其余 `observe`。这是试验性筛选阈值，不是上线标准。留出组只给候选组合，未知或非候选退回无记忆。分别核对救回、带坏、相对空手净增及始终合用的表现。无自动上线或信任写回。

## 运行公开回归

进入项目目录，使用装好开发依赖的 Python 环境。下面只跑公开用例，不会启动正式提交或复用独立题。

```bash
python -m pytest -q --no-cov tests/test_joint_01_05.py tests/test_m4_02.py tests/test_m4_03.py tests/test_m4_04.py tests/test_m4_05.py
```

这组测试分别检查有时间限制的更正、一次补查、证据组合、原文定位和联合交付。`--no-cov` 只用于定向回归。完整项目的覆盖率验收仍使用项目默认命令。

## 运行本地代码检索对照

从仓库根目录使用合成的小样本，比较无记忆和稀疏检索。请为每轮输出设置不同的文件名，避免覆盖之前的结果。

```bash
python -m benchmarks.coding --manifest benchmarks/coding/fixtures/mini.json --arms no_memory sparse --seed 17 --output benchmarks/results/coding-memory-mini.json
```

[代码任务说明](../../benchmarks/coding/README.md)列出了隔离运行方式。带外部模型的实验可能产生费用。运行前确认材料可以发给供应商。也可以通过[控制台手册](../manual/library.md)了解运行、榜单和比较视图。

## 运行差旅数据集评测

差旅数据集用 `manifest.json` + `arcs.jsonl` 描述"一条用户旅程 + 若干探针"，
由 `--kind travel` 适配层转成统一的评测记录。适配层只读数据文件，金标只用于判分，
不进入被测系统。

```bash
.venv/Scripts/python.exe -m benchmarks.vertical.multi_cli \
  --kind travel \
  --dataset F:/path/to/real-seed-pilot-v0.2.0 \
  --arms no_memory sparse_evidence sparse_evidence_dated recency_evidence \
  --output benchmarks/results/vertical-travel-pilot.json \
  --dump-evidence benchmarks/results/vertical-travel-pilot-evidence.jsonl
```

- `--dataset` 传**数据集目录**（里面要有 `arcs.jsonl`），不是单个文件。
- 读取端走本地 Ollama 的原生 `/api/chat`，并已带 `think=false`；
  默认模型是 `dmsa-eval-qwen3:4b`，可用 `--model` 与 `--ollama-url` 改。
- 每次运行请用不同的 `--output` 文件名，历史结果不覆盖。
- `--dump-evidence` 会把每题每臂的证据原文落成 JSONL，用于人工复核。
- 断点续跑加 `--resume`，检查点与结果同名（`.checkpoint.jsonl`）。

产出多两行差旅域槽位级指标，判定对象是**槽位的当前有效值**：

| 指标 | 含义 |
|---|---|
| `travel_slot_hit_rate` | 应命中的槽位被召回的比例 |
| `travel_svr_rate` | 命中里出现应失效值（已被取代 / 已过期 / 已删除）的比例 |
| `travel_delete_not_applied_rate` | 已删除的偏好仍出现在命中里的比例 |
| `travel_adoption_rate` | 应采纳的当前值出现在答案里的比例 |
| `travel_ignored_rate` | 应忽略的值没有被当作现状使用的比例 |
| `travel_per_proxy_rate` | 记忆把偏好写成否定时的**词面代理**比例，不等于已验证的记反率 |
| `travel_exclusion_positive_mention_rate` | 排除类槽位的值被非否定语境提及的比例（诊断量，单次例外会合法提到） |

否定语境按**子句**判定：相邻分句的否定不会污染本句的值。
不可判定的指标记 `null`，不写成 0。

### 把 mem0 / memobase 放进同一张表

外部记忆后端可以直接作为臂参与同一轮评测：reader、提示格式、判分函数与差旅槽位
指标全部复用，唯一变量是"证据来自哪个记忆系统"。

```bash
.venv/Scripts/python.exe -m benchmarks.vertical.multi_cli \
  --kind travel \
  --dataset F:/path/to/real-seed-pilot-v0.2.0 \
  --arms no_memory sparse_evidence mem0 memobase \
  --output benchmarks/results/vertical-travel-3way.json
```

- `mem0` 走自托管 Mem0 的 `/memories` 与 `/search`；`memobase` 走 Memobase 的
  `/blobs/insert`、`/users/buffer/.../chat`、`/users/profile/...` 与
  `/users/event/search/...`。默认地址是本机容器（`127.0.0.1:18888` 与
  `127.0.0.1:8019`），可用 `--mem0-url` / `--memobase-url` 改。
- Memobase 需要令牌：从环境变量 `MEMOBASE_API_KEY` 读取（不落盘、不进 argv）。
  令牌缺失时该臂在报告里记 `skipped` 并写明原因，**不写 0**。
- 写入与检索都很贵：Memobase 单次写入可达上百秒。同一旅程（`arc_id`）的多个
  探针共享一次写入，但跨旅程不共享。
- 外部后端不返回会话级映射，`evidence_recall` 恒为 `null`，不伪造。
- 报告里的 `Skipped arms` 段会列出被跳过的臂与原因。

### 从控制台页面发起

控制台「发起评测」页多了一个 **差旅记忆评测（可对比 mem0 / memobase）** 模板，
表单字段：数据集目录、输出文件名、臂、top-k、题量上限。

- 启动控制台时用 `--dataset-root` 放行仓库外的数据集目录（可重复传），
  例如 `--dataset-root F:/path/to/fh-travel-memory-eval/private/datasets`。
- 目录里必须含 `arcs.jsonl`，否则拒绝启动。
- 模板不暴露模型、URL 与密钥参数：模型走本地 Ollama 默认值，后端地址走本机默认
  地址，令牌只从环境变量读。

```powershell
.venv/Scripts/python.exe -m dmsa.console.cli --database ~/.dmsa/coding-memory.sqlite \
  --repo-root . --allow-jobs --dataset-root F:/path/to/fh-travel-memory-eval/private/datasets
```

数据集形态与金标语义见[垂直领域评测设计](../../internal/research/designs/vertical-domain-memory-evaluation.md)，
槽位级判定实现见 `benchmarks/vertical/travel_metrics.py`。

## 复核一条结果

1. 固定输入、源码快照、模型配置、数据库版本和随机种子。比较两种策略时只改变约定的因素。
2. 先用手写的正确答案和错误答案检查评分规则。必要证据、允许缺省的背景和明确不能出现的内容分开记录。
3. 在隔离环境中运行。记录实际返回的原文、来源、条件、条数、拼接后的长度和耗时。使用真实任务时，另存实际执行过的测试结果。
4. 分开统计有依据却返回空、没有依据时正确留空、依据返回不全、整对通过。报告分母和失败例。缺少记录时标为无法判定。
5. 公开开发题可用于调试。独立题一经使用即成为已见题，后续验证另出新题。冻结题和评分器有错误也保留原始结果并附解释。

## 发布边界

本地报告标为 `official_score: null · 本地代理指标`。正式成绩只能来自授权平台。正式跑分前核对许可、题单、执行器、提交渠道、模型范围与数据流向。隔离每个实验分组，冻结策略，禁止利用答案调参或把任务结果写回对照库。

[方法卡](method-card.md) · [论文与代码](paper-mapping.md) · [检索策略](../algorithms/research.md)
