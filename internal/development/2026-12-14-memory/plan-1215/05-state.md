# Agent 开发任务书 · 05 失效传播、影子加工与集成

第一轮 D1–D6，D11–D12 负责统一集成 · 最高难度 · 要求能处理并发、事务、删除与版本快照。

[总计划](../1215创新完善与开发计划.md) · [原设计](../design/05-state.md) · [上轮任务书](../prompts/05-state.md) · [本轮复现](reproduce.md) · [证据](../../../../docs/note/1214创新方向/plan-1215/evidence.json)

## 可直接发给编辑器的任务

你负责 Hermetic-DMSA 的 05 失效传播、影子加工与集成。在项目目录 `F:/Jensen/code/agent-memory/hermetic-dmsa` 工作。先读本项目约束、最新代码和本任务的失败用例，核对当前改动是否已修复。已修复就补回归保护并说明证据。保留其他 Agent 的工作，避免同时编辑同一文件。

维持外部只需 Add/Search，禁止新增必填字段、依赖外部任务反馈或环境感知。只用临时库与模拟适配器，不接真实模型，不改默认策略，不改论文库，不读取封存题。不得把内部夹具的结果说成双接口效果。

**改动范围**　src/dmsa/memory/ 下列模块及对应测试。可增加本方向专属测试。你是共享入口、配置和迁移的唯一合并人。涉及其他模块时先收取该模块的交接。

[kernel/support_shadow.py](../../../../src/dmsa/memory/kernel/support_shadow.py) · [kernel/support_shadow_replay.py](../../../../src/dmsa/memory/kernel/support_shadow_replay.py) · [kernel/support_verify.py](../../../../src/dmsa/memory/kernel/support_verify.py) · [kernel/support_state.py](../../../../src/dmsa/memory/kernel/support_state.py) · [kernel/support_rebuild.py](../../../../src/dmsa/memory/kernel/support_rebuild.py) · [kernel/support_policy_gate.py](../../../../src/dmsa/memory/kernel/support_policy_gate.py) · [kernel/support_store.py](../../../../src/dmsa/memory/kernel/support_store.py) · [coding/search_flow.py](../../../../src/dmsa/memory/coding/search_flow.py) · [coding/storage_write.py](../../../../src/dmsa/memory/coding/storage_write.py) · [coding/models.py](../../../../src/dmsa/memory/coding/models.py)

### 开发顺序

1. 先复现 E1、E2。清除和派发须有明确先后界限。只做一次“先读标记，再异步发送”仍有竞态。设计同一作用域的代次与派发协调，旧队列失效、任务入队与发送边界可检验。适配器调用不持有数据库写锁。清除后不再派发旧任务。
2. 已发请求无法撤回。响应写入与最终代次校验必须原子，过期、无权、清除、超时一律不复活记录或缓存。覆盖清除后同名 scope 重新创建。区分可复用推理缓存键和实验记录键，后者包含干预顺序、观察节点、映射、模型及版本。
3. 从当前作用域独立枚举持久键，和独立重算结果做双向差及状态、依据组、版本比较。不要忽略空图。分开统计档位 0/1/2 的写后成本、读时求解、索引更新与最终时延。
4. D1 先约定主体、有效时间、已知版本、清除代次、权限、重写、说明、剩余额度的内部传递。由你唯一合并共享入口、迁移与配置。D11 起验收 01 → 05 → 02 → 04 → 03 的交付路径。补回来源须重新过筛。回退时不恢复已删除数据。

### 必测用例

- 模拟适配器配可控屏障，分别在排队、准备派发、在途、回包待写时清除。前两类零新调用，后两类零重新入库。模拟撤权、跨用户、重启、同名重建。
- 空图 ghost、多余键、缺键、状态正确但依据组错、错版本。验证器须精确报差异，不能在检查中先修复再报告一致。
- 直接撤根、独立备选、同根复制、无根环、迟到更正、历史回看和升级中断。对照独立全量计算，失败时先禁用受影响读路径。
- 核查 CLI 与 Compose 的模型配置差异。用模拟计数验证普通 Add/Search 和可选反馈路径分别产生多少请求，禁止真实外发。

### 起步测试

在 hermetic-dmsa 目录执行。以下只覆盖已有部分，新增测试须一并运行。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
& .\.venv\Scripts\python.exe -B -m pytest -q tests/test_support_proposal.py tests/test_support_shadow_cases.py tests/test_support_index_lag.py tests/test_support_roots.py tests/test_support_propagation.py tests/test_support_properties.py
```

### 验收与交接

首轮交 01 事件约定，交 02/03/04 同一快照与共用预算，交 06 各档真实开关和耗时。第二轮只集成各模块已交接的改动，附旧库升级、重启、降级和回退证明。清除、越权、过期确定值、预算或历史一致性硬例失败时禁止建议启用。

回复包含改动文件、根因、修复前后最小输入和实际输出、执行命令、通过与失败数量、未验证项、跨模块依赖和回退步骤。若未解决，交出可重现的最小失败样例，不要仅给完成百分比。
