# DMSA 与 RSI：反馈与策略演进

Compose 默认打开 `DMSA_RSI_ENABLED=true` 与 `DMSA_RSI_MODELS=true`。
memory 统一管理记忆和策略；agent-mcp 通过 HTTP 桥接，rsi-advisor 通过统一 API 提交进化请求。
旧独立数据库卷保留。

1. `POST /search` 经 RSI 检索时返回 `trace_id` 和 `data`；可选 `task_id` 绑定任务、可选 `repo`
   选择仓库分区（实际 scope 为 `user#repo`），`POST /add` 同样接受 `repo` 并回显。
2. `POST /feedback` 传 `user_id`、`trace_id`、`outcome`（success/failure）、
   `kind`（unknown/exact_miss/redundancy/missing_context/identifier_confusion/
   stale_evidence/coarse_chunk/missing_relation/missing_structure）、`relevant_ids`。
   相关 ID 必须属于该轨迹所在分区，允许标注漏召回来源。重复反馈幂等，冲突拒绝。
3. 新反馈自动触发进化。诊断是切片感知的：同类失败至少两次且分布在两个不同切片，
   并且有相关来源标签，才会生成候选。
4. 决策模型只能选择确定性候选，文本模型解释。仅策略和诊断计数发送给模型。
5. 取最近至多 100 个带标签的开发样本，按各自轨迹记录的 `top_k` 和显式生效日做配对回放，保持相同证据预算。
   所有样本召回与 NDCG 不下降、没有召回收益的样本不变贵、且至少一个严格改善才通过。
6. 通过检索门禁后还要过任务级门禁：`POST /task_result` 记录的真实任务结果与已确认
   证据拼成任务样本，候选策略若让任何已成功任务丢失当时被确认的证据即被拒绝
   （`task_gate_rejected`）。没有任务样本时拒绝通过。只有失败样本时可能通过此项检查，`no_successful_tasks` 表明没有受保护的成功任务。
7. 活动策略按 scope 持久化，下一次搜索立即使用；写锁下复核基线与语料指纹，
   复核范围是回放样本实际涉及的分区集合。`POST /rsi/rollback` 传 `user_id`、
   `version`，恢复该 scope 已保存的基线或通过策略。

显式传入的 `valid_at` 会写入 RSI 轨迹，策略回放与任务门禁都沿用该日期。历史版本和专项视图单独检索，不返回 RSI 轨迹。日期会传到检索层，能否识别限时规则仍取决于启用的策略。五项实验策略全关时，五月查询仍可能收到仅适用于四月的原句，见[本地开发检查](../evaluation/progress.md)。

需要逐条计入验证时，先提交明确的相关来源，再提交成功结果。没有标签只记录整体成功，后补标签不会追溯增加验证数。

`dmsa.gradient.meta_evolution.compare_proposers(rsi, scope, budget_replays=6)` 是外层比较：
在等回放预算下让确定性提案器与模型辅助提案器跑同一批带标签样本，只写一条
`meta_evolution` 审计事件（每臂状态、候选数、回放数、通过数、最优均值指标、错误类型），
不激活任何策略；是否打开 `models` 仍由人决定。只有存在通过门禁的候选时才给出胜者，
平局判给确定性提案器。

`POST /rsi/evolve`（别名 `/rsi/propose`）接收 `{"user_id":"项目名"}`，用于重试。
模型失败时反馈仍保存，并显式记录 model_fallback，使用原有确定性候选继续相同回放门禁。
事件保留错误类型和 HTTP 状态，不保存原始 provider 错误；可以 evolve 重试模型。
所有接口复用实例 API Key，其持有者具有实例级管理权限；scope 不是独立租户认证。

页面 RSI 区域每十秒读取最新 100 条事件，展示模型名、调用状态、耗时、候选、回放、
活动策略和回滚版本。调用成功不意味着策略改善；这是开发集检索代理指标，不代表任务通过率。

Codex 支持 `DMSA_CODING_MEMORY_URL` 与 `DMSA_ENV_FILE`。重新加载 MCP 连接后，
search/record/feedback/task_result 进入统一服务。旧本地库保留。
本地 stdio 模式下 `dmsa_coding_memory_status` 会直接回报 RSI 是否启用、`models` 开关
与当前活动策略，便于确认链路真的生效而不是靠猜。

```powershell
'{"user_id":"hermetic-dmsa"}' | docker compose --profile rsi run --rm -T rsi-advisor
docker compose --profile mcp --profile rsi up -d --build --wait
```

轨迹存储本地查询正文，需保护数据库卷；查询不发送给策略模型。
sparse-dev 仍是稀疏检索；向量模型需要 competition profile。
