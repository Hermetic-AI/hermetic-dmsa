# DMSA 差旅检索核查｜开关、候选与排序

2026-12-18 · 本机诊断 · [实施方案](plan.md) · [聚合记录及代码指纹](../../../benchmarks/results/dmsa-retrieval-audit-1218.json)

**五项实验策略默认关闭。01 与 05 同开能修复一部分空结果，五项全开仍会漏答。** 查找、采纳偏好和模型评分是三个不同环节。本次只重放查找，未重新生成答案、调用裁判或改动旧实验。各表均为本地代理指标，`official_score` 为 `null`。

## 1. 去哪里看开关

| 位置 | 已核验的行为 | 最容易误解的地方 |
|---|---|---|
| [控制台记忆项目](../../../src/dmsa/console/static/js/views/systems.js) 和 [后端配置](../../../src/dmsa/console/comparison/config.py) | 本地分支可选 dmsa、sparse、no_memory、mem0、memobase。当前本地连接只保留 arm | 页面上没有五个研究开关。往连接里额外填字段未必会保存 |
| `%USERPROFILE%/.dmsa/travel_console.py` | 本机启动器开放写、任务、模型三种权限，未显式设置五个变量 | 允许调用回答模型，并不会创建记忆嵌入器。进程仍可继承父环境 |
| [横评 worker](../../../benchmarks/comparison/adapters.py#L144) | 每题创建一个内存库。dmsa 用实例策略，sparse 搜索时另传 `SearchPolicy(dense_weight=0, experience_weight=0)` | 实验分支与控制台记忆浏览所用的数据库不同。sparse 的显式读策略还可能和写策略不同 |
| [内核构造](../../../src/dmsa/memory/coding/engine.py#L55) 和 [加载工厂](../../../src/dmsa/memory/kernel/features.py) | 未显式传入策略时才从进程环境加载。显式策略优先，方法上的策略也能覆盖实例默认值 | 改环境不会改变已创建的实例。核对写入、查找两次实际策略 |
| [HTTP 服务](../../../src/dmsa/mcp_server/http/app.py#L108) 和 [CLI](../../../src/dmsa/mcp_server/http/cli.py#L100) | 认证后的 `GET /status` 返回该服务的 features、embedding 和 vector_index。冻结策略、candidate-chain、competition 会传显式策略 | 这是独立记忆 HTTP 服务的接口，不能据此证明 8775 横评 worker 的配置。Compose 也需显式传入变量 |
| [检索实验室](../../../src/dmsa/console/api/search_basic.py#L28) | 允许覆盖部分权重和预算。独立的 [混合搜索](../../../src/dmsa/console/api/search_advanced.py) 另有参数 | 调大 dense_weight 不会注入模型，实验室配置也不会自动同步到横评 |

本次用项目虚拟环境新建 `LocalAdapter("dmsa")`，五项均为 0，`embedder=None`。默认 exact、sparse、dense、experience 权重各 1，anchor 为 0.6。权重是通道有候选时的系数。未提供向量、经验卡或锚点时，系数本身不能产生证据。基础原文写入、精确匹配、FTS、子串、锚点、倒数排名融合和装包路径仍在。库中部分写入逻辑，例如断言登记，也独立于读侧开关。

从 8775 读取到旧实验 `exp_e1761b8683ab452f9ebf569b03147ab5` 的 DMSA 快照，内容为 local_python、arm=dmsa、top_k=5、concurrency=1、timeout_sec=300。没有 worker 的环境、有效策略、向量调用和索引指纹。旧结果与全关重放一致，但多个组合也产生相同结果，无法唯一倒推上次进程的开关。当前源码的本地构造没有传 embedder。以上不能推广到其他进程、部署或版本。

### 五项规则和其他研究方向

| 编号 | 环境变量 | 读写入口和触发条件 |
|---|---|---|
| 01 局部更正 | `DMSA_FEATURE_SCOPE_REVISION` | 读时按条件和范围筛选断言，有明确主体和条件时补偏好来源。档位 2 另有提交后回放钩子，依赖供给器 |
| 02 补查 | `DMSA_FEATURE_RECHECK` | 首轮有可跟进的线索才可能多取证据。当前调用在稠密候选进入之前 |
| 03 证据组合 | `DMSA_FEATURE_EVIDENCE_SETS` | 参与候选筛选和证据组合，重点测多证据与预算紧张的题 |
| 04 原文定位 | `DMSA_FEATURE_SOURCE_SPAN` | 参与原件选择与片段定位，短句题很难验证长原件能力 |
| 05 失效传播 | `DMSA_FEATURE_SUPPORT_STATE` | 核对支持状态、争议、撤回和历史。当前 [search_flow.py](../../../src/dmsa/memory/coding/search_flow.py#L75) 在档位 2 还会同步支持状态，不代表自动触发模型回放 |

统一取值为 0、1、2。0 沿用原路径，首轮消融只比较 0 和 1。2 的含义按模块查，不能当作通用增强档。01、05 的交互很重要。只有二者同开、先前通道完全无结果、查询不超过 180 字符、分区不超过 min(240, candidate_limit) 时，[已有双字兜底](../../../src/dmsa/memory/coding/semantic_focus.py#L198)才可能在完整、单行、至多 600 字符的用户原件中补选。只要先搜到一条无关记录，这个兜底就可能跳过。第三题正好命中一条未写出座位值的追问。

06 是独立评测，03.1 是离线协同贡献分析。01.1、07、08、09 分别涉及当前任务状态、字段共识、来源追踪和增量重算，可参见[任务状态实现](../../../src/dmsa/memory/kernel/task_state.py#L89)及[接口约定](../../../docs/api/api-reference.md#task-lineage)。它们依赖显式项目状态读取、声明的来源或投影缓存，普通差旅 search 没有自动走这条路径。RSI 反馈、模型辅助和向量服务也另有入口，本次每题重建内存库，无跨题策略学习。不能用这三题判断所有创新方向的价值。

### 只读自查

在 hermetic-dmsa 目录的 PowerShell 执行。下方命令只新建本地空库，显示这个新进程看见的配置，不改变运行中的控制台。

```powershell
@'
from benchmarks.comparison.adapters import LocalAdapter
from dmsa.memory.kernel.features import feature_levels
from pprint import pprint
a = LocalAdapter("dmsa")
try:
    pprint(feature_levels(a.memory.policy))
    pprint({"embedding": a.memory.retriever.fingerprint,
            "dense_weight": a.memory.policy.dense_weight})
finally:
    a.memory.close()
'@ | .venv/Scripts/python -X utf8 -
```

只给一个对照实例开启 01 和 05 时，推荐在 Python 中构造显式策略。上线前要通过 worker 快照核对。手改系统环境会污染同一进程树下继承环境的其他实验。

```python
from dmsa.memory import CodingMemory
from dmsa.memory.kernel.features import load_policy

core = load_policy(environ={
    "DMSA_FEATURE_SCOPE_REVISION": "1",
    "DMSA_FEATURE_SUPPORT_STATE": "1",
})
memory = CodingMemory(":memory:", policy=core)
memory.close()
```

## 2. 三道已见题的开关对照

首先纠正数据口径。**调用和落库是真实的，三题的偏好情节是合成续写。** 核对差旅 v0.4 原始 arcs 和测试切片，三题均标记为 synthetic=true、MEMORY_ARC。各自首轮来自真实种子，后续是合成轮次。数据清单的审核状态是 DRAFT、需人工复核、test_frozen=false。此处只用已经公开结果的三道题复盘，未评价剩余测试题。

问题与历史不改写，按原适配器顺序合并会话，每题全新内存库，先写入后检索。单元格为首条包含参考值的名次，横线代表前五条均未出现。仅是文本出现，尚未核对否定、生效时间和是否采纳。

| 策略 | 明确偏好 | 只读安排 | 拒绝删除 | 参考值进入前五 |
|---|---:|---:|---:|---:|
| 五关，无向量 | — | — | — | 0/3 |
| 01+05，无向量 | 1 | 1 | — | 2/3 |
| 五开，无向量 | 1 | 1 | — | 2/3 |
| 五关，本机 Nomic 原文 | 2 | 1 | 2 | 3/3 |
| 01+05，本机 Nomic 原文 | 1 | 1 | 2 | 3/3 |
| 五开，本机 Nomic 原文 | 1 | 1 | 2 | 3/3 |

无向量穷举 32 个二值组合。含 01 和 05 的 8 组均命中前两题，其余 24 组均未命中。这个差别说明两个开关的**组合**能改变结果，不能将改善单独归功于更正算法或撤回算法。旧实验第三题的回答只重复了任务，没说出参考值，模型却给了 1 分。旧榜单的 1/3 是裁判通过率，不能解释成正确证据命中率。

为排除仅凭结果猜机制，又在单独的内存进程记录了 01+05 下 [short_matches 的调用位置](../../../src/dmsa/memory/coding/search_flow.py#L92)。第一、二题分别进入一次并补到 1 条、2 条候选，第三题先已有 1 条普通候选，根本没有调用该函数。这解释了为什么“只有弱命中也允许补搜”值得单独试验。

## 3. 开发集扩展与干扰测试

同一版本的 dev 中只取 MEMORY_ARC。90 条记录只含 10 种问题文本。34 题有 2 条历史，37 题有 3 条，19 题有 4 条。55 题需要采纳偏好，其中 9 题要求两项。另 35 题无须采纳，其中 27 题明确要求忽略。安全类、未标原始会话和未见测试题未参与这一轮。

每个需要的字段取最后一次标注为 upsert 的来源用户消息，按原文完整匹配去掉来源头的检索结果。问题和原文进入检索，标注只做离线对照。首条命中指第一条包含任一所需来源的完整正文，前二、前五指在同一次 Top 5 结果的对应前缀中找齐全部所需来源。多字段题可能首条命中但没找齐，所以两列不一定递增。匹配规则会漏算有效节选，也不能验证删除流程所需的全部上下文。后续应改用稳定来源 ID 与可接受证据组合。

| 原始历史，55 题 | 首条命中 | 前二找齐 | 前五找齐 | 交付的总条数 | 另 27 道应忽略题中仍返回旧写入的题数 |
|---|---:|---:|---:|---:|---:|
| 五关，原检索 | 18 | 9 | 9 | 38 | 0 |
| 01+05 | 26 | 17 | 17 | 55 | 18 |
| 五开 | 26 | 17 | 17 | 55 | 18 |
| 五关，二元组加三元组 | 26 | 55 | 55 | 115 | 27 |
| 五关，Nomic 原文 | 35 | 55 | 55 | 167 | 27 |
| 五关，Nomic 区分查询和文档前缀 | 26 | 54 | 55 | 167 | 27 |
| 五开，混合字组和 Nomic 原文 | 35 | 55 | 55 | 115 | 27 |

55 题总共只有 167 条消息。Nomic 原文一组返回了全部 167 条，单看前五会高估检索能力。旧偏好返回也不等于模型误用，有时需要历史解释。对于明确要求删除或隔离的信息，还要单独检查是否允许进入模型上下文。旧策略 0 条旧记录同时伴随 17 道正例完全无结果，也不能据此断定它最安全。

### 给每道正例前置相同的 12 条人工干扰记录

干扰记录覆盖同事座位、会议安排、其他业务的长期偏好等，固定在同一用户的历史最前方。总候选增至 14–16 条。此处未随机位置，结果只用于定位风险。完整干扰文本在聚合记录的 stress_prefix。

| 55 题，均要求采纳 | 首条命中 | 前二找齐 | 前五找齐 |
|---|---:|---:|---:|
| 五关，原检索 | 18 | 9 | 9 |
| 01+05 或五开，无向量 | 18 | 9 | 9 |
| 五关，二元组加三元组 | 18 | 46 | 55 |
| 五关，Nomic 原文 | 18 | 27 | 55 |
| 01+05 或五开，Nomic 原文 | 18 | 27 | 46 |
| 五关，混合字组和 Nomic 原文 | 18 | 41 | 55 |
| 五关，混合字组和 Nomic 双前缀 | 18 | 46 | 55 |

**优先解决排第一和有效性过滤。** 加干扰后 18 种配置首条都只命中 18 题。朴素叠加向量甚至让混合字组的前二找齐从 46 降到 41。下一步逐题检查 01+05 与向量相互影响的 9 个差额，区分候选补入、融合排序和交付筛选，不据此关掉状态检查。

## 4. 复核条件

- 汇总 JSON 保存完整矩阵、输入 SHA-256、代码指纹、策略、模型摘要、固定干扰句和分场景计数。图表没有写入旧榜单。flags 位序是 01、05、02、03、04，11000 即 01+05。
- 读取 v0.4 的 arcs.jsonl 与 [load_travel](../../../benchmarks/vertical/travel.py) 同 ID 的记录。仅按开发集和类别选择。消息顺序与原适配器一致，所有消息按一次 add 放进同一个 session，固定 request_id 为 case、用户为 probe、session_id 为 session。每题、每配置重新建库。
- 每组比较 00000、11000、11111。再交叉原始查询或混合字组，向量关闭、raw、prefix，以及有无 12 条干扰。前者使用内核默认查询，混合组仅在隔离 Python 进程临时把 recall.query_terms 改为先原有三元组再追加 query_terms(q, 2)，按出现顺序去重并保留前 64 项。二字项走现有 LIKE 子串通道。未增加持久索引，也未改任何产品文件。
- Nomic 通过 [垂直评测适配器](../../../benchmarks/vertical/embedders.py) 访问本机 Ollama 的 OpenAI 兼容接口，768 维。raw 不加前缀，prefix 分别加 `search_query: ` 与 `search_document: `。按模式隔离内存向量缓存，检查向量入库行数和查询缓存。各模式同一文本复用向量，本次不统计延迟。没有调用云模型、生成模型、外部记忆系统或新版本裁判。
- 这些数字只评估来源文本能否被找到。开发样本高度重复，合成干扰共享模板，不能当成 55 次独立真实任务或产品准确率。控制台原记录保留。此轮不改变正式验收状态。
