# 证据检索：代码锚点与排序

`CodingMemory` 在用户 scope 内保存原始有序消息，并按消息切成最多 1800 字符的重叠
片段。每个片段保留原消息字符偏移、角色、请求、会话、路径、符号和保守 outcome。
出现错误/失败文本时标记 `observed_failure`；显式通过文本标记为
`reported_success`；其他内容标记 `unknown`。它不执行输入代码，也不把自述提升为验证成功。

可选实验在词项预算内优先保留编号和问题尾部。来自双字、三字和子串的同一切片可以只计最高一次贡献。时间排序只在已可见的候选中调整顺序，将当前、历史和本次例外分开。指定日期时仍依赖原有时间过滤。当前规则仅覆盖少量中文属性与场景，不能保证识别所有主体和条件。同分扩展时保留调整后的原件次序。

SQLite WAL 事务同时写入幂等 request、原始消息、FTS5 切片和 scope revision。
幂等哈希包含 session 与完整、有序消息字段。相同重试返回原 revision，不同内容冲突。
普通 `chunks` 表用主键、scope 和邻居复合索引保存元数据，FTS5 通过 rowid 连接；
scope 编码为独立全文词项，与查询联合匹配后才应用候选上限，避免扫描其他用户的全部切片。
早期直接存入 FTS 虚表的数据库会原子迁移并保留稳定 ID。精确路径/符号与 FTS 通道通过
稳定的 reciprocal-rank fusion (RRF) 合并；精确词项通道按命中词项数排序，子串通道按命中
词项数排序后再截断候选。选取阶段按会话限额和字符预算控制重复。
证据文本包含 request/session/message 及字符 offset 引用。

写入门控每次判定都记进常驻计数器 `dmsa.write.admission.<reason>`
（reason ∈ novel / idempotent / empty_content / transient_noise / redundant /
conflict_candidate，
用 Counter 而不是规模直方图），拒绝分布由 `benchmarks.coding.write_gate_report`
汇总成各 reason 的计数与占比、总拒绝率，未知 reason 单列不混入。计数器是进程内
累积的本地代理观测，不是全量历史库统计；跨进程/跨重启的累计需要调用方导出注册表
后再离线合并。

FTS5 虚表使用 `tokenize='trigram'`（`src/dmsa/memory/coding/schema.py`）。`unicode61` 把
一整段无空格文本当成单一 token，中文查询因此零召回；trigram 按字符三元组建索引，
CJK 与 ASCII 混排都能命中，并支持子串匹配。三元组带来一个下限：任何短于 3 个字符的词项
没有对应三元组，例如 `db`、`脱敏`、`游标`。`tokenize.query_terms` 在查询侧把 CJK 连续段
展开成滑窗三元组、ASCII 段保留整词，去重后上限 64 个词项，再以 `OR` 组合进带 scope 约束的
MATCH 表达式按 BM25 排序；短于窗口的词项交给 `storage_queries.substring_candidates` 的
LIKE 兜底通道，同 scope 内对 `text/paths/symbols` 做转义后的字面子串匹配并以 `candidate_limit`
限额，RRF 权重沿用 `sparse_weight`。LIKE 是 scope 内全表扫描，成本随该 scope 切片数线性增长，
因此只在查询确实包含短词项时才运行。查询侧还会把蛇形、点分和驼峰标识符拆成片段，
例如 `missing_required_columns` 同时产生 `missing`、`required_columns` 与相邻组合，避免
查询里的组合名与源码中的函数名片段不一致时漏召回。旧库分词器不匹配时，初始化会删除
触发器和虚表，按 trigram 重建并 `rebuild`，`chunks` 原文与稳定 ID 保持不变。

`coding.ranking` 在通道融合之后提供确定性的证据质量先验，只调整已有候选的分数，不创建新候选、不覆盖 RRF。查询特征包括三词短语、标识符片段、去掉单字噪声后的 CJK
三元组、文件路径和关键词。证据侧按以下信号加减分：行首代码结构（只认 `def/class/return`
等代码行，避免英文散文里的 `if/for` 被当成代码）；代码块 `path=` 命中查询中的文件时
视为可直接采用的补丁；同时出现代码与显式验证（`pytest ... pass`、`全部通过`）时加分；
证据符号片段覆盖查询关键词时加分；`旧会话`、`历史修复尝试`、`未通过验证` 等失败尝试标记
降权；长中文重复填充文本在没有代码时按低信息密度降权。历史 `[tool_use Write]` 整文件快照
是旧版本镜像，排序时降权并在证据装包阶段直接跳过，宁可不返回也不把过期文件内容注入当前仓库。
这些先验只影响排序与装包，不改变召回通道；其效果仍需代理噪声集与真实 Coding Agent 配对任务
测量，不能当作论文实验结论。

邻居扩展与关系扩展的分数按折扣系数下压，保证扩展证据永远排在它的父命中之后。折扣作用在
证据质量调分之后的最终分上，而该分数可能是负值（先验扣分超过通道 RRF 贡献时，常见于没有
代码结构的纯散文或日志片段）：直接乘折扣会把负分放大成更接近零的数，使扩展证据反超父命中，
把真正命中查询词的切片挤到后面。因此实际取 `min(父分 × 折扣, 父分 − EXPANSION_EPSILON)`，
间隔常量取 `1e-9`，在双精度下足够区分且不影响正分场景原有的折扣比例。

`coding.episodes` 在写入时构造会话级经验卡：把同一 session 的多轮消息按写入顺序合并，抽取
症状、根因、失败尝试次数、最终补丁（路径与正文）以及补丁之后出现的显式验证结论，形成一条
`[episode]` 开头的独立证据切片。经验卡只在“存在补丁且其后有显式验证”时生成，未验证的尝试
不会被复制成经验；同一 session 只保留最新一张，旧卡片与其精确词项一起删除。原始消息切片不受
影响，仍作为可追溯的原始证据。经验卡不调用模型、不执行文本中的命令，也不把自述升级为已验证
事实；它只是把已存在于会话里的显式内容压缩成可复用的工程经验视图。

验证行与补丁的绑定分两档（`adapters.code.match_rank`）：测试文件名与被改模块对应
（`<模块>.py` / `test_<模块>.py` / `<模块>_test.py`）为强绑定；测试按功能分文件、被改模块位于
包内且测试路径除通用测试目录外不带包信息时（`src/click/core.py` 之于
`tests/test_arguments.py`），只能按包范围回退，且仅当该档只有一个候选补丁时才生效；扁平布局
（`src/cache.py`）不做回退。回退提高了应绑未绑的覆盖率，也会在包内遇到无关测试时产生错绑，
两项代价在 `benchmarks/coding/attribution_audit.py` 的反例集上分别计数。

回退档不只改变归因口径，它**改变了写入路径产出的证据本身**：`verdicts` 现在按最高档挑候选
补丁，于是包范围回退会多绑出验证事件，`coding.episodes` 随之多生成经验卡、`[anchors]` 行随之
减少，检索排序与装包结果都跟着变。在 28 题的冻结语料上实测（`benchmarks/coding/
evidence_relaxation_impact.py`，严格档用只认文件名的 `match_rank` 补丁实现）：
严格档 28/28 逐字复现历史 `visible_hash`，放宽档只有 18/28；原始证据 13/28 发生变化，
256 token 可见窗口 10/28 发生变化，token 总量变化 +2831（放宽档多数题变长，最多的一题
1039 → 1703）。因此**任何以「证据逐字复现历史」为前提的历史数字，在放宽档下都不再成立**，
需要重跑才能与当前代码对齐；严格档仍可通过 `attribution_audit --strict` 那样的 `match_rank`
补丁复现。

`coding.packing` 负责证据挑选：`top_k` 只作为上限，实际返回受 `evidence_limit`、分数下限
`score_floor_ratio`、最小条数 `min_evidence`、单会话 `per_session_limit` 与单路径
`per_path_limit` 共同约束，再叠加词项近重过滤与字符/token 预算。默认额度与平台契约固定的
`top_k=100` 同量级：早期把上限设成 12 条的"紧凑包"在真实平台快照上把交付量压到请求量的 12%，
风格参照类证据几乎检索不到。`min_evidence` 保证分数断层时不会只剩一条。

证据质量调分（代码密度、词组重合、路径命中、验证标记、结果标签）作用在通道 RRF 分数之上，
但它的量级比相邻名次之间的通道分差（rank 1 的 1/61 与 rank 12 的 1/72 相差约 0.0025）大一个
数量级。`SearchPolicy.adjustment_weight`（默认 `0.25`）把调分缩放到同量级，使其只能在同分附近
改变先后，不再整体压过通道排名；`reported_success` 的结果先验单独保留在通道分之上，幅度同样与
通道分同量级。平台轨迹里的 `[thinking]` 推理段落是根因与结论所在，按散文处理会被误判为低价值
证据，因此单独加分并免除"无有效词汇"扣分。

装包时来源头除来源引用外还带 `[path=…]` 与 `[symbol=…]`：语料里约一半切片没有文件路径，
只有符号信息，缺了它 Agent 无法判断该改哪个文件。工具调用前缀带来的伪符号（`tool_use`、
`tool_result`、`file_path` 等）在写入符号索引前剔除，避免制造假命中。

历史整文件写入是旧快照，直接注入会让当前仓库回退到过期版本。整条消息的首片带
`[tool_use Write]` 标记，续接片看起来像普通代码，因此按来源消息整体判定并整条剔除。

检索与写入都把外部网络调用排除在数据库锁之外：查询向量化与远端向量检索发生在锁外，SQLite
读写各占一个短临界区；向量发布也移到事务之前，因此慢上游不会阻塞同进程的其他 Add/Search。
代价是稠密通道与库内快照之间存在极小的时序窗口，SQLite 仍是事实来源，召回 ID 仍需经同 scope
校验。

确定性 `ExperienceCard` 视图从每个候选来源切片中抽取显式标记的症状、根因、动作、失败尝试、
验证和条件行，并保留消息序号、原始字符区间、路径、符号与 outcome。它不调用模型、不执行文本中
出现的命令，也不把推断或自述升级为事实；没有显式槽位时保留完整来源切片作为唯一 evidence。
该视图在当前版本按需重建，没有独立数据库副本。检索以很小的确定性 prior 区分显式 bug/feature
问题，并只在查询明确询问失败经验时提升 failed-attempt 卡片；`reported_success` 来源获得极小
加分，`observed_failure` 来源轻微降权，但 prior 不会创建召回候选或覆盖 RRF，
因此尚不能解决语义相似但根因相反、版本冲突或大语料候选池漏召回。这是可解释的首个切片级基线，
不是完整的 episode/card 检索架构，必须由四档噪声代理集和实际 Coding Agent 对照实验验证。

可选 embedder 通过 `embed_batch` 注入，必须提供稳定 fingerprint/name 与 dimension；
所有向量必须数量、维度正确、有限且非零。默认 dense 实现为进程内、scope 内精确扫描
参考实现，最多接受 policy 中 `dense_scan_limit` 个 chunk；超过时显式报错。可选 Qdrant
ANN 后端按 fingerprint/维度分 collection，并在 ANN 查询前以原生 payload filter 限定
`user_id` 与 fingerprint。召回 ID 再经 SQLite 同 scope 读取校验，因此过期/孤儿点不会暴露
来源。SQLite 仍是事实来源；Qdrant 不可用时返回 typed error，不会静默回退。写入先幂等
upsert Qdrant，再提交 SQLite；失败写入可能留孤儿向量，但孤儿不会通过 SQL 校验，重试会覆盖
相同稳定 point ID。删除先删 SQLite，再清除远端所有 DMSA collections 的 scope 点；若远端
失败，SQL 已不可见数据，仍需重试删除以满足物理清理。SQLite 向量副本保留为离线精确参考与
恢复依据。

向量副本按 float32 小端字节存放（1024 维约 4KB），而不是 JSON 文本（约 14KB）：余弦相似度对
1e-7 量级的截断不敏感，但存储成本相差三倍以上，直接决定一次完整评测（150 任务 × relevant 与
noisy 两种条件）能否落在磁盘容量内。历史数据里的 JSON 文本仍可读，迁移不需要重建语料。

向量行另带一列 `text_hash`（正文摘要），写入侧据此按内容寻址复用：同一段正文在同一模型下的
向量必然相同，因此重复正文直接复用已算结果，只对缺失部分调用嵌入模型。评测语料里大量切片是
重复的仓库文件片段与 agent 状态消息，实测全库 302143 条切片只有 153234 条不同正文，复用后
嵌入调用量减少约一半，而检索结果不变。`vectors` 表按作用域删除时一并清理，复用池随语料收缩。

`corpus_state(user_ids)` 在单个 SQLite 只读事务中读取排序后的 scope epoch，并返回
`CorpusState(revision, fingerprint)`。epoch 在删除后继续单调递增，避免清空再写入产生 ABA
指纹。稳定的随机 corpus ID 也纳入 fingerprint，区分 revision 相同但来源不同的独立数据库；
全局 generation 同样纳入 fingerprint，因为 FTS5 的 BM25 全局统计会受其他 scope 写入影响。
离线配对回放应在两臂前后读取相同 scope 集合并确认 fingerprint 未变化。policy 的
`max_chars` 与 `max_tokens` 均是输出预算，权重必须有限且有界。

`estimate_tokens(text)` 用字符与 UTF-8 字节混合近似模型 token（CJK 约 1 字 1 token，
ASCII 与代码约 4 字节 1 token），覆盖中文、长标识符以及来源头部；它不是指定 tokenizer
的精确计数。检索与回放共用这一函数。单条证据无法完整装入剩余预算时，保留正文前缀并追加
`[truncated]` 标记，而不是整条丢弃；剩余空间不足以保留 160 字符可辨识正文时才跳过。

同一实例的读取与写入事务共享 RLock，搜索和幂等预检不能看到该连接的未提交数据。
embedding 在写事务之外执行，事务内再次检查幂等键。多个实例通过 SQLite WAL 和 busy timeout
协调。单实例数据库读取串行化，吞吐量及 1.8B token 规模尚未验证。

## 代码锚点层

`coding.code_anchors` 从轨迹原文里确定性地抽取"代码结构事实"，不做语义推断：

| 证据形态 | 锚点 kind | 字段 |
|---|---|---|
| `diff --git` 与 `+++ b/path` | `modifies` | path |
| `--- a/path` | `mentions` | path |
| ` ```lang path=x ` 代码块 | `mentions` | path |
| `class` / `def`（AST 优先，正则兜底） | `defines` | 限定符号及其逐级缩写 |
| `tests/x.py::test_y` | `test` | 完整测试 id |
| `File "x.py", line N, in f` | `frame` | path 与函数名 |

补丁行先还原为真实代码行（只保留新增与上下文行，删除行不参与判定），因此 `+class`、
`+    def` 这类带补丁前缀的声明同样能被识别为定义。`defines` 抽取默认走标准库 `ast`
（`ast.parse` 代码视图）：注释与字符串里的假定义不再计入，限定链含外层函数
（`Outer.method.inner`）；不能整段解析时（截断 diff、非 Python）回退正则，正则只把
类算上级（嵌套函数限定为 `Outer.inner`），两类限定符号都生成逐级缩写变体。每个切片的锚点写入 `code_anchors` 表，
按 `(user_id, term)` 建索引；`SearchPolicy.anchor_weight`（默认 `0.6`，范围 `[0, 10]`）
控制该通道的 RRF 权重，设为 `0` 可在配对回放里关闭锚点召回而不影响其它通道。

证据文本在来源头之后追加一行 `[anchors] path::symbol; ...`，把"这段历史到底改了什么"
变成结构化可消费信息，而不是让 Agent 自己从散文中推断。

## 仓库快照与失效标注

`coding.snapshot` 用标准库 `ast` 扫描工作区的 Python 文件，产出仓库相对路径、文件内容
指纹与限定符号（如 `Handler.handle_request`）。`CodingMemory.save_repo_snapshot(user_id, root)`
把快照写入 scope；检索时据此判断历史锚点是否仍然成立：路径在快照中消失、或限定符号与其
末段名称都找不到时，证据被标注 `[stale]` 并轻微降权，但原文仍然返回，避免把"过期"当成
"无用"。没有快照时不做任何失效判断，因此线上与离线评测路径不受影响。

快照只描述 Python 源码事实，不推断调用关系、数据流或跨语言依赖；非 Python 文件只记录
路径与指纹，不参与符号判定。

## 代码骨架与工程关系

`coding.skeleton.extract_skeleton(text, depth)` 从证据正文里确定性地抽出代码结构行
（`class` / `def` / `import` / 装饰器等，最多 `depth` 行），证据装包时以 `[skeleton]`
段追加在来源头之后。它只做行级识别，不解析语义、不改写正文；`SearchPolicy.skeleton_depth`
（默认 `6`，范围 `[0, 40]`）设为 `0` 即完全关闭该段，因此可以在配对回放里单独测量它的收益。

`code_relations(user_id, chunk_id, rel_type, target)` 把锚点转成工程关系边：`defines` 锚点
产生 `defines_symbol`，`test` 锚点产生 `validates_test`，路径锚点产生 `touches_file`。
`SearchPolicy.relation_window`（默认 `0`，需手动开启，范围 `[0, 20]`）开启后，装包阶段会对前
`relation_window` 条已选证据做一次同 target 的关系扩展（"改了同一文件 / 定义了同一符号 /
被同一测试覆盖"的历史切片），扩展项分数按 `RELATION_DISCOUNT` 折扣，保证排在原始命中之后。
关系边的显式锚点部分只来自轨迹原文；另有确定性 AST 结构推断部分（见下）。

`coding.code_structure.extract_structure(text)` 在同一段代码文本上确定性推断三类结构
关系边（第 17 项剩余）：调用图 `calls`（函数限定名 → 被调名字链，去掉 `self.`/`cls.`
前缀，嵌套函数各归各的作用域）、数据流 `flows`（返回值来源符号 → 函数；本地赋值回溯，
内建名剔除）、跨文件依赖 `imports`（`import`/`from` 目标模块，相对导入保留点前缀）。
只做静态语法推断，不追踪 `getattr`/反射动态目标；代码视图解析失败回退为空。代码视图
按三层取用：围栏代码块逐块成视图；无围栏时取 diff 还原的整段视图；整段解析失败时按
顶层 `def`/`class` 切块逐块解析（统一 diff 还原出的多是函数中部截断片段，只有携带
完整 def/class 头的块才可能成边，纯中部碎片保持无边）。关系边经
`anchor_store.insert_structure` 写入 `code_relations`，rel_type 分别为 `calls_symbol` /
`returns_from` / `imports_module`，与显式锚点关系一起被 `relation_window`（默认关闭，
需手动开启）同目标扩展
消费。单段文本最多 32 条结构边，防止长日志放大索引体积。

## 仓库维度分区

`scope_key(user_id, repo)` 返回 `"user#repo"`（`repo` 为空时退化为 `user_id`），该复合键是
写入、检索、向量、锚点、关系、快照、语料指纹与 RSI 轨迹共用的唯一分区键，因此不同仓库的
证据不会互相召回，也不会互相污染回放样本。`repo` 在所有接口上都是可选增量参数，缺省行为与
旧版本完全一致。

分隔符 `#` 不允许出现在 `user_id` 或 `repo` 中：一旦允许，`a#b` 就无法反向归属，按用户清理
数据时会漏删或误删相邻子域，`scope_key` 会直接抛 `CodingMemoryValidationError`。

`delete_scope(user_id)` 不带 `repo` 时清理该用户的主 scope 与全部仓库子域（子域清单来自
`scope_partitions`），带 `repo` 时只清理该分区；向量索引按同一批 scope 逐个删除。
`scope_epochs` 中的已清空 scope 会保留 epoch，以维持语料指纹单调、避免"清空后重写"产生
ABA 指纹。`save_repo_snapshot(user_id, root, repo=...)` 写入与检索相同的分区，因此仓库级
失效标注只对该仓库的历史证据生效。

## Lineage 通道（默认关闭）

`memory_lineage` 表只登记**派生层**的元数据，不复制原文，也不为每条切片建 PMD 节点：原文仍以 `chunks` 为唯一事实来源。边类型是封闭的 `DERIVED_FROM`（经验卡 → 本次原文切片）与 `SUPERSEDED_BY`（旧卡 → 同会话新卡）。写入经验卡时在同一事务内登记两种边；同会话更新不再物理删除旧卡，而是把旧卡 `outcome` 标为 `superseded` 并保留精确词项与 FTS 索引，因此旧经验仍可被召回。

`SearchPolicy.lineage_window`（默认 `0`，需手动开启，范围 `[0, 3]`）控制这条通道：为 `0` 时行为与旧版完全一致——装包阶段照常过滤 `superseded` 卡；大于 `0` 时旧卡可以进入结果、带 `[superseded by ...]` 标记并降权（幅度 `2 × adjustment_weight × 0.01`，与 RRF 相邻名次差同量级）。由于新旧卡文本高度相似，旧卡常被近重过滤压掉，因此**新卡同时带 `[supersedes ...]` 标记**，保证"这条经验已有更新版本"能真正送到 Agent。降权只发生在已有候选上，不创建候选、不覆盖通道 RRF。

`SearchPolicy.verification_weight`（默认 `0`，需手动开启，范围 `[0, 1]`）控制验证强度先验：只在候选切片或其派生卡存在 `test` 锚点、且锚点路径与证据路径**显式重合**时加成；`pytest ... passed` 这类自述验证不构成锚点，测试通过也不推断它覆盖了整个补丁。`superseded_evidence` 诊断提案打开 lineage 通道，`overclaimed_verification` 提案提高验证权重，两者都只能由离线 RSI 提案器给出；服务不会自行激活。

**但"能提案"不等于"能被门禁晋升"。** 实测配对回放（自建合成语料，非官方成绩）：

| 指标 | 默认（`lineage_window=0`） | lineage（`=1`） |
|---|---:|---:|
| 平均 recall | 1.00 | 1.00 |
| 平均 NDCG | 1.00 | 1.00 |
| 取代信息送达率 | 0.00 | 1.00 |
| `offline-rsi-gate-v2` | — | **拒绝** |

固定门禁只认 recall / NDCG / token，要求至少一例严格改善；lineage 不制造新的相关命中，只是在已有候选上标注"这条已被取代"，因此两臂检索质量相同，门禁按设计拒绝自动激活。这是正确的行为，不是缺陷：**lineage 是透明度通道，不是排序优化通道**，它应由调用方按场景显式打开（例如需要审计"结论是否已被推翻"的调试会话），而不是靠只认排序指标的门禁自动上位。若将来要让它自动晋升，必须先扩展门禁维度（把"取代信息送达率"纳入接受条件），并重新标定。

**更新（2026-12-08，待优化点 #7 已解决）：** 门禁已扩展为 `offline-rsi-gate-v3`，把「取代信息送达率 / provenance 正确性」作为全测或全不测的透明度维度纳入接受条件，并重标定成本规则（实测透明度收益可为标记文本付 token）。同语料重放下 lineage 以送达率 0.00→1.00 严格改善、无任何回退，`gate_passed: true`——lineage 现在可自动晋升。详见 `docs/algorithms/offline-rsi.md` 与 `docs/evaluation/paper-mapping.md`。

复现：

```bash
python -m benchmarks.coding.lineage_ablation --out benchmarks/results/lineage.json
python -m benchmarks.coding.lineage_replay --out benchmarks/results/lineage-replay-gate-v3-1208.json
```

注意：`benchmarks/results/lineage-replay.json` 是 gate v2 时期的历史结果，旧合成语料在现行写入管线下已产生不了取代关系，不可复现；新语料按 kernel 取代语义构造（早期补丁通过 → 同补丁失败验证 → 最终修复通过）。

`[episode]` 经验卡是 lineage 图的一等节点：`CodingMemory.dag_view(user_id, node_id, hops, as_of)` 以任一切片/经验卡为中心做确定性双向遍历，返回 PMD 的四个面——`parents`（派生来源链，沿 `DERIVED_FROM` 上溯）、`children`（派生卡链，下行）、`siblings`（与直接派生来源共派生的其它节点）、`versions`（`SUPERSEDED_BY` 取代链，旧 → 新）。`hops` 限 1..8、视图节点数上限 200、`as_of` 时间旅行不回溯；原文表仍是唯一事实来源，视图只读不建节点、不做语义推断。

条件化冲突分支：`episode_versions` 按 `(patch_key, cond)` 维护有效版本，同条件互斥才冲突——失败判定只失效同条件的有效版本，新卡只从同条件的已关闭前驱接 `SUPERSEDED_BY`；不同条件的卡并存为分支。条件只来自验证消息的显式观测行（复用 kernel 观测抽取器：`metric=... actual=... expected=... <cond>=...` 或口述条件句），同键异值视为条件歧义回退无条件语义；无条件判定（`cond=''`）维持既有互斥语义。注意条件行与判定行的口径边界：`actual=` 断言展开行按判定规则算失败，作为条件载体会额外触发失效事件，条件句应使用不含判定信号的口述形式。

隐式条件（离线可选路径）：`coding/implicit_conditions.py` 用注入的文本模型从验证消息自由文本抽环境/场景限定词，严格校验（JSON 形状、键值字符集、至多 4 对）后与显式条件融合——显式键优先，模型只补显式没有的键，同一模型回答内同键异值歧义回退无条件；`rekey_conditions` 离线重算 `episode_versions.cond`（按卡的验证证据所在消息逐条融合、先者优先、原子提交，任一条抽取失败全部回滚），只改条件键分组、不重放历史失效与取代判定。写入路径不调用模型，零依赖口径不变。

边界：这是"派生层 lineage"，不是完整 PMD DAG——`MemoryLayer` 与 `CodingMemory` 仍未共享记忆（经验卡不复制进 pmd 存储）；lineage 边只表达"由谁派生"和"被谁取代"，不表达调用图、数据流或跨文件依赖（那三类结构关系在 `code_relations`，见「代码结构关系推断」）；近重过滤仍可能在端到端检索中压掉旧卡，所以 `[supersedes]` 标记比 `[superseded]` 更可靠。

## 展示窗口与证据装包

评测里"证据能否被执行"取决于展示窗口，而展示窗口**不由证据决定**：

- 主展示窗口来自 `public_solver.excerpts`：只用 query 里的标识符词（`[a-zA-Z_]\w{2,}` 去掉
  停用词）对包内每个 `ClassDef` / `FunctionDef` 的完整源码片段打分
  （`8 × 词等于节点名 + 4 × 词包含于节点名 + min(片段内出现次数, 3)`），按分数降序贪心填入，
  总预算 5500 字符，超过 4500 字符的单节点直接跳过。**证据里出现的路径与 hunk 行区间不参与
  这个选择**，注释写明"只用 query 定位，使每个臂拿到相同的源码与编辑权限"。
- 受证据影响的只有补读通道：`chain_read.targeted` 从证据前缀解析
  `entry=` / `implementation=` / `patch_check=` / `historical_test=` 目标，最多返回两个不重叠
  窗口，每个窗口由 `source_read_trials.read_window` 截到 256 token。
- 解题器的编辑权限与展示行绑定，因此模型照证据行号去改未展示的行，会被
  `range outside shown lines` 拒绝。

实测后果（`benchmarks/results/budget-ablation-1206.json`，逐 attempt 聚合）：证据预算 256 时
证据被截断到 0 个 hunk；512 时 36 个 hunk 只有 4 个可执行（11%），12 行有 hunk 的题里有 8 行
**一个可执行 hunk 都没有**；768 时 60 个 hunk 里 16 个可执行（27%），14 行里有 6 行全不可执行。

`evidence_packaging.apply_mode` 提供两种可选装包口径，默认 `keep` 保持历史行为：

| 模式 | 做法 | hunk 可执行 | 有 hunk 但全不可执行的行 | passed |
|---|---|---:|---:|---:|
| `keep`（默认） | 不动证据与窗口 | 4 / 20 | 8 | 0 |
| `augment` | 把证据 hunk 指向的源码窗口补进展示源码 | 12 / 12 | 0 | 0 |
| `prune` | 把指向未展示代码的证据整条剔除 | 4 / 4 | 0 | 0 |

两种模式都把"有 hunk 却完全不可执行"的行数降到 0，但 **passed 都没有变化**；而且失败模式会
转移：剔除臂在 humanize 上出现 4 行 `range outside shown lines`，首轮预算 512/768 的保持臂在
marshmallow 上同样有 4 行越界编辑。也就是说，越界编辑不是装包单独造成的，抬高首轮预算本身就会
让模型尝试编辑未展示的行。

上表是在**严格档证据**（放宽档落地之前的代码）上测的。为了在当前代码上做同题同噪声同重复的
配对对照，另跑了证据 512 / 首轮 256 的两臂（`benchmarks/results/
budget-ablation-1206-packaging.json` 与 `budget-ablation-1206-packaging-paired.json`，各 16 行）：
`keep` 的 hunk 可执行 2/22（9%）、`augment` 22/22（100%），但 `pass` 与 `edit_status` 的变化
列表都是空（两臂都是 applicable 6、passed 0）；`augment` 把 `first_complete` 从 12 降到 10
（boltons noisy 两次重复），按 attempt 归一的输入 token 从 3072.9 涨到 3203.8（+4.3%）。失败
模式从 `keep` 的 6 行 `unknown file or invalid inclusive range` 换成 `augment` 的 4 行
`src/marshmallow/schema.py:655` 语法错误加 6 行 JSON 残缺。**结论仍是默认 `keep`**：补窗买得到
hunk 可执行率，买不到 passed，还多付 4.3% 的输入 token。

**passed 这个指标对提示微扰极度敏感。** 原预算（证据 256 / 首轮 256）下的 `base_prune` 臂把 4 条
humanize 通过行全部打成失败，而它的证据窗口里根本没有 `diff` 块，剔除逻辑本应什么都不删；实际
差异只有证据末尾的一个换行符（449 → 448 字符，`rstrip` 后逐字相同）。逐题核对
（`benchmarks/coding/prompt_perturbation.py`，`benchmarks/results/prompt-perturbation-1206.json`）：
16 行里 12 行的回答变了，4 行的 `pass` 翻转，失败原因是
`assert '1000.0 sextillion' == '1.0 septillion'`。同题同提示的 `base_window` 臂则 16/16 证据、
提示指纹、回答全部一致，`pass` 零变化，说明跨会话生成是确定的，翻转来自那一个字符。因此**任何
改动提示的臂（预算、装包、检索）都不能把 `pass` 的变化归因于改动本身的语义**，`pass` 的噪声底
至少是一行四分之一的翻转率。`prune_evidence` 早期实现无条件走 `"\n".join(splitlines())`，会在
什么都没剔时吃掉末尾换行；现已改为没有丢弃任何块时逐字返回原证据，并在真的丢弃时保留末尾换行
（`tests/test_public_solver_repair.py` 三项回归测试）。

修复之后又用三个只改证据空白的语义中性臂复核了噪声底（`benchmarks/coding/budget_arms.py` 的
`base_nl_strip` / `base_nl_extra` / `base_nl_lead`，各 16 行，与 `base` 同一实验目录同一会话；
结果见 `benchmarks/results/prompt-perturbation-arms-1206.json`）：去掉末尾换行让 8/16 行的回答
改变、4 行 `pass` 翻转；末尾多一个换行让 16/16 行的回答改变、4 行 `pass` 翻转；开头多一个换行
让 6/16 行的回答改变、0 行 `pass` 翻转。合计 48 行里回答变 30 行（62.5%）、`pass` 翻转 8 行
（16.7%），而这 8 次翻转全部落在 `base` 的那 4 条 humanize 通过行上（被两个不同扰动各翻一次）。
也就是说 **base 的 4 条通过在证据块任一侧多一个或少一个换行时就全部消失**：`pass` 不是稳定属性，
而是特定提示字节序列的确定性函数。因此历史对照臂 `first512` 的 `passed` 0 → 2 与本轮所有臂的
`pass` 差异都不能解释为改进或退化；能站住的只有有机制解释的两项——首轮预算 256 → 512 把
`first_complete` 从 12/16 抬到 16/16（截断消失），以及证据被截断的行数可由预算与装包改变。

环境缺陷（结构化输出残缺载荷）：Ollama 0.11.6 在 `format` 约束下，当**单个字符串值**写得足够长时
会在中途中止生成，返回只有 `model/created_at/response/done` 的残缺载荷（`done=false`、无 usage
统计），重发三次结果逐字相同。定位过程与实测边界（同一个真实 prompt，`benchmarks/results/
ollama-schema-predict-1206.json` 与本轮补充探针）：

- 与采样无关：换 `seed`（43 / 44 / 7 / 2024）、`temperature=0.2`、`repeat_penalty=1.1`、
  `top_k=1` 全部得到同一个 777 字符的残缺载荷。
- 与上下文长度无关：`num_ctx` 4096 / 8192 / 16384 无差别。
- 与 schema 形状无关：旧 schema、求解器实际发送的 schema、`format: "json"` 都会失败。
- 真正的原因是字符串长度：`num_predict` 320 正常返回（777 字符、`done=true`），352 起失败；
  给 `replacement` 加 `maxLength` 后 300 / 400 / 500 / 600 / **610** 都能返回完整可解析 JSON，
  **620** 与 700 仍失败（`benchmarks/results/ollama-schema-predict-1206-maxlen.json`，在真正失败的
  `ev768_out512` 臂上测）。在本来正常的提示上加 `maxLength=400` 不引入新失败（`out512` 的回答与
  无上限逐字相同）。

**截断无法避免。** 在每一个可用的上限上，模型写出的 `replacement` 都正好等于上限（600 档是 600 字符、
610 档是 610 字符），说明它想要的替换比中止阈值更长；任何允许完整替换的上限都会触发中止。因此收紧档
只能把「整行丢失」换成「编辑被长度上限截断」。实测后果：4 行修复行的补丁能编译（`edit_status=edited`），
测试给的是语义断言失败 `assert '1000.0 sextillion' == '1.0 septillion'` 而不是语法错，所以没有静默写入
坏代码；但同题同噪声的 `base` 与 `out512` 只用 163 字符就通过，**无法证明截断没有把一个正确修复截坏**
——不截断的那条路径本身就会中止。

因此 `benchmarks/coding/generation_cache.py` 在原样重发全部失败之后，逐档收紧 `replacement` 的长度
上限（600 → 400 → 200）重试，并在返回载荷里写下 `dmsa_schema_fallback`。**主路径请求体不变**，
只有原样重发全部失败才走收紧档，所以既有回答缓存与既有结果文件都不受影响；走收紧档的行必须按
`schema_fallback` 单独标注，它们与未收紧的行不可直接比较。修复前该缺陷污染了所有
`first_limit ≥ 384` 的臂（`ev768_out512` 与 `ev512_out512_window` 在 humanize/ca892b3 上共 8 行
`incomplete_generation`）。

## 主指标：失败模式分布

`pass` 不再是主指标。噪声底实测（48 行里 `pass` 翻转 8 行、全部落在同一个项目的 4 条通过行上）说明
它在这个样本量下不可用；`benchmarks/coding/failure_modes.py` 把主指标换成**首轮与最终失败模式
分布**，分类只依据实测出现过的错误字符串前缀，没见过的字符串一律进 `other` 并原样保留前缀。

| 模式 | 触发前缀 |
|---|---|
| `malformed_json` | `incomplete JSON or malformed edit` |
| `unknown_file_or_range` | `unknown file or invalid inclusive range` |
| `outside_shown_lines` | `range outside shown lines or invalid replacement` |
| `python_syntax` | `Python syntax` |
| `overlapping_edits` | `overlapping edits` |
| `generation_payload` | `generation response lacks usage statistics`（基础设施缺陷） |
| `applied` | 空错误且 `edit_status == edited` |

两份分布的 `other_prefixes` 都是空：分类器覆盖了全部实测字符串，没有被吞掉的失败原因。

**昨晚冻结回放（`benchmarks/results/failure-modes-1206-frozen-fresh.json`，132 行）** 主臂
`fixed` / `named` / `observed` 各 28 行完全相同（证据逐字节一致）：首轮 `malformed_json` 14（50%）、
`python_syntax` 4、`outside_shown_lines` 4、`applied` 6；最终 `malformed_json` 13、`python_syntax` 7、
`outside_shown_lines` 2、`applied` 6。对照臂 `first384` / `first512`（各 8 行）首轮
`malformed_json` 是 **0**，只有 `python_syntax` 2、`outside_shown_lines` 2、`applied` 4。

**本轮消融（`benchmarks/results/failure-modes-1206-relaxed.json`，176 行）** 同一机制在另一个模型上
复现：首轮预算 256 的 `base` 有 4/16 行 `malformed_json`，`out512` 与 `out768` 都是 **0/16**。
代价是失败模式迁移而不是消失——`unknown_file_or_range` 从 8/16 升到 12/16，`applied` 保持 4/16。
抬高证据预算则相反：`ev768` 的 `malformed_json` 升到 12/16（75%）；`ev512_window`（补窗）把
`unknown_file_or_range` 清零，但换成 4 行 `python_syntax` 加 6 行 `malformed_json`。

**因此「首轮预算 256 → 512」这条收益现在有机制级证据**：它把 `malformed_json` 这个失败模式清零
（两个独立数据集、两个不同模型、两种生成协议下都成立），而不是靠 `pass` 的变化来主张。
`pass` 仍作为附属字段保留，但不再用于判断改动好坏。

### 多次生成 + 多数票为什么救不回 pass

`benchmarks/coding/pass_vote.py` 实现了两种投票，并如实报告投票是否有信息量：

| 模式 | 口径 | 组数 | 多数通过 | 平票 | 有分歧 | `vote_informative` |
|---|---|---:|---:|---:|---:|---|
| `repeat` | 同一 `(题, 噪声, 臂)` 的多次重复 | 88 | 8 | 0 | **0** | **false** |
| `variant` | 调用方显式声明的语义中性变体 | 8 | **0** | 2 | 2 | true |

- **跨重复投票是空操作**：88 个键的两次 repeat 在提示指纹、回答哈希与 `pass` 上全部相同
  （`temperature 0` + `seed 42` + deep flush 下生成是确定的），所以 `split_groups = 0`。
- **跨变体投票把唯一能通过的组打成平票**：4 个语义中性变体（`base` / `base_nl_strip` /
  `base_nl_extra` / `base_nl_lead`）× 2 次重复，在 `humanize/ca892b3` 的两个噪声上都是 4 票对
  4 票，弃权；其余 6 组全票失败。于是多数通过数为 0。
- 区间口径把噪声底实测的单行翻转率（8/48 = 16.7%）当作每行不稳定概率 `p`，取
  `rate ± 1.96 * sqrt(p(1-p)/n)`：`variant` 模式 n = 8 时半宽 0.258，`repeat` 模式 n = 88 时半宽
  0.078。**各行独立的假设未验证**，区间只用于阻止把微小的 `pass` 差异当成信号。

结论：在当前样本量下 `pass` 不可用作主指标；跨重复投票无信息，跨变体投票得 0。跨不同处理的臂
投票是错的，因此变体集合必须由调用方用 `--arms` 显式声明。

## 中文短词和向量候选

原件写着“以后坐过道”，提问写成“过道座位怎么订”。两句共有“过道”两个字。只切连续三个字时，问题里的“过道座”无法匹配原句。实验策略在原有通道之外保留双字，跳过已经被原通道覆盖的短词。在当前分区里选最多十二个低频双字，按命中的不同双字数排序。每个数据库只缓存最近一个分区的倒排表，修订号改变后重建。首次查询要支付建表成本。

`SearchPolicy(cjk_bigrams=True)` 启用该通道。`dense_only=True` 只让向量生成候选。两项默认都关闭。混合组中，每个候选按各通道的权重除以 60 加名次所得的分数累加。合并之后仍须核对来源可见性、证据有效性与交付预算。精排模型只能给出已有候选的排列。

`dmsa.memory.capture_search()` 可作为上下文管理器，按调用收集检索轨迹。以 `rank.` 开头的阶段保留名次，其余阶段描述集合或排除原因。看到双字命中只能说明候选出现过，只有最终交付列表能说明回答器收到什么。

## 扩展能力

写入门控与遗忘淘汰、条目信任模型与因果归因、端到端有效性度量、程序性记忆、团队作用域
与写冲突仲裁、多跳迭代检索与召回解释、记忆合并与跨仓库迁移、稠密混合检索与重排、时序
as-of 查询各自独立成篇，见 [Coding Memory 扩展能力](coding-memory-extensions.md)。

### 检索实验的边界

用 `retrieval_trial(protect=True)` 包裹写入和读取可让全角编号进入写入判定，比较时用检索别名，保留原件、偏移与向量输入。日期、数字、否定词有变化的记录不因近似而直接合并。已被旧写入门控拒绝的记录不会凭空补回。

时间实验只在可见证据内调整同属性、同条件的排序。完整的「截至2025年4月2日」按服务本机日历日结束时刻收紧写入时间和版本上限，不把普通日期或版本号视为历史截止日。没有写入时间的旧资料不进入这种回看。显式 `valid_at` 描述事实有效日，独立于写入上限。精确到秒的回看应使用 `AsOf(timestamp=...)`。

### 增量双字索引实验

仅在独立实验库中调用 `dmsa.memory.coding.pair_store.install(memory.store.db)`。它会持写锁回填，并安装持久触发器，之后即使关闭试读也有写入成本。普通库不自动安装。读取时按分区、双字和原件号取倒排，与旧路径共用排序和历史过滤。缺少就绪标记或触发器时回退。实验结束可直接丢弃临时库。

`python -m benchmarks.comparison.pair_cost` 分别写入一千、一万和十万条合成原件，计时不含向量和生成。计时中的冷查指首次调用双字检索，操作系统磁盘缓存可能已热。最后用旧路径检查相同查询的顺序。
