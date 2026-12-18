# Agent 开发任务书 · 01 条件化局部更新

第一轮 D1–D6 · 高难度 · 目标是不同人不串、改回去算一次新事件、同一请求重试不重复写。

[总计划](../1215创新完善与开发计划.md) · [原设计](../design/01-scope.md) · [上轮任务书](../prompts/01-scope.md) · [本轮复现](reproduce.md) · [证据](../../../../docs/note/1214创新方向/plan-1215/evidence.json)

## 可直接发给编辑器的任务

你负责 Hermetic-DMSA 的 01 条件化局部更新。在项目目录 `F:/Jensen/code/agent-memory/hermetic-dmsa` 工作。先读本项目约束、最新代码和本任务的失败用例，核对当前改动是否已修复。已修复就补回归保护并说明证据。保留其他 Agent 的工作，避免同时编辑同一文件。

维持外部只需 Add/Search，禁止新增必填字段、依赖外部任务反馈或环境感知。只用临时库与模拟适配器，不接真实模型，不改默认策略，不改论文库，不读取封存题。不得把内部夹具的结果说成双接口效果。

**改动范围**　src/dmsa/memory/ 下列模块及对应测试。可增加本方向专属测试。共享入口 search_flow.py、storage_write.py、models.py、配置和数据库迁移只交接口需求，由 05 集成。评测和金标归 06。

[coding/scope_reconcile.py](../../../../src/dmsa/memory/coding/scope_reconcile.py) · [coding/scope_store.py](../../../../src/dmsa/memory/coding/scope_store.py) · [kernel/scope_revision.py](../../../../src/dmsa/memory/kernel/scope_revision.py) · [kernel/scope_guards.py](../../../../src/dmsa/memory/kernel/scope_guards.py)

### 开发顺序

1. 先复现 A1、A2。检查主体提取、候选匹配、覆盖决策、去重、事件写入、读取过滤各步，分清原文仍在和事实状态正确。
2. 自动覆盖必须有同一主体、同一属性与相交范围的依据。支持带明确来源的名字更改。无依据的子串、代词、别名只召回候选。多个候选不可决时保留待决记录。不要写人名特例。
3. 用现有请求幂等约定防重复投递。新请求先检查当前状态，再决定是否有新版本、语气或来源。相同值再次出现能改变证据和有效期，不可全历史按值去重。核对重启与并发请求。
4. 有效时间和已知版本分开。对部分例外按范围和时间求交，保留其余有效部分。补历史数据时区分可重放原件与无法还原的旧状态。向 05 提交必要的模式变更说明。

### 必测用例

- Ann/Anna、张明/张明远及同名跨用户各查两次并交换顺序。明确“Ann 更名为 Anna”单独测，防止一刀切禁用合法更名。
- 工作日咖啡→牛奶→咖啡，三个不同事件应可回看三种时点。相同请求重试不能重复计版，周末偏好不动。
- 确认 450→可能 480→正式 480，第二步不能替换，第三步应确认。加问句“改成 480 好吗”和“其他部门改 480”作反例。
- 下月开始、只在四月、五月才得知三月有更正，检查生效前、起点、结束日和得知前后的读视图。外部不支持的时点用模块测试，单列证据。

### 起步测试

在 hermetic-dmsa 目录执行。以下只覆盖已有部分，新增测试须一并运行。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
& .\.venv\Scripts\python.exe -B -m pytest -q tests/test_scope_store.py tests/test_scope_revision.py tests/test_scope_guards.py tests/test_scope_wiring.py tests/test_scope_acceptance.py
```

### 验收与交接

交给 05 一组按提交顺序排列的事件、作用域、旧新关系、有效区间及应失效的范围。给 06 交同义变体与应保持不变的邻近案例。验收要求定向用例无误覆盖，目标更新全部生效，且重试、关闭与重启可重放。不要通过降低所有更新率消除误改。

回复包含改动文件、根因、修复前后最小输入和实际输出、执行命令、通过与失败数量、未验证项、跨模块依赖和回退步骤。若未解决，交出可重现的最小失败样例，不要仅给完成百分比。
