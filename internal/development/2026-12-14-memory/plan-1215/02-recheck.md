# Agent 开发任务书 · 02 库内证据复查

第二轮 D7–D10 · 中等难度 · 等 05 的读取约定与 03 的装包边界就绪。目标是每次额外读取都能说明它找到了什么。

[总计划](../1215创新完善与开发计划.md) · [原设计](../design/02-recheck.md) · [上轮任务书](../prompts/02-recheck.md) · [本轮复现](reproduce.md) · [证据](../../../../docs/note/1214创新方向/plan-1215/evidence.json)

## 可直接发给编辑器的任务

你负责 Hermetic-DMSA 的 02 库内证据复查。在项目目录 `F:/Jensen/code/agent-memory/hermetic-dmsa` 工作。先读本项目约束、最新代码和本任务的失败用例，核对当前改动是否已修复。已修复就补回归保护并说明证据。保留其他 Agent 的工作，避免同时编辑同一文件。

维持外部只需 Add/Search，禁止新增必填字段、依赖外部任务反馈或环境感知。只用临时库与模拟适配器，不接真实模型，不改默认策略，不改论文库，不读取封存题。不得把内部夹具的结果说成双接口效果。

**改动范围**　src/dmsa/memory/ 下列模块及对应测试。可增加本方向专属测试。共享入口 search_flow.py、storage_write.py、models.py、配置和数据库迁移只交接口需求，由 05 集成。评测和金标归 06。

[coding/recheck_lookup.py](../../../../src/dmsa/memory/coding/recheck_lookup.py) · [kernel/recheck.py](../../../../src/dmsa/memory/kernel/recheck.py) · [kernel/recheck_merge.py](../../../../src/dmsa/memory/kernel/recheck_merge.py) · [kernel/recheck_types.py](../../../../src/dmsa/memory/kernel/recheck_types.py) · [kernel/recheck_signals.py](../../../../src/dmsa/memory/kernel/recheck_signals.py) · [kernel/support_recheck.py](../../../../src/dmsa/memory/kernel/support_recheck.py)

### 开发顺序

1. 复现 B1。区分“只调用一次查询函数”和“实际执行几次 SQL”。为所有目标共享候选额度、截止时间与读取上限，避免每目标各取满额再汇总。重复项不能导致无界补读。
2. 先做缺口分类。已有足够候选就交给 03，状态错误交给 05。仅为可查的引用、修订或条件触发一次批查。整个查询使用同一作用域、可见版本、有效时间、授权和清除代次。
3. 补回的更正只提供候选和优先关系。与 03 统一算上来源头、标记、换行、字符和 token。独立开 02 时也须严格满足额度。无空间不能把失效旧值恢复成当前答案。
4. 诊断模式记录触发原因、目标、实际 SQL 与返回行、首轮已有和新增来源、是否进入最终响应、耗时与失败降级。避免记录用户原文。

### 必测用例

- 两个引用目标合计限 1 行、重复引用、零额度、最后一个目标超时、失效修订、无授权来源。
- 95 字已有结果加 45 字更正、预算 100，最终必须 ≤100。加恰好装下、少一字符、少一个 token 和 top_k=1。
- 首轮只见修订号，补查命中新条款。再构造首轮已有正确条款、确实无条款、引用跨用户及引用晚于读取快照四组。
- 与不补查、等行数加宽、等延迟加宽分别对照。不要读金标触发复查。

### 起步测试

在 hermetic-dmsa 目录执行。以下只覆盖已有部分，新增测试须一并运行。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
& .\.venv\Scripts\python.exe -B -m pytest -q tests/test_internal_recheck.py tests/test_recheck_lookup.py tests/test_recheck_wiring.py
```

### 验收与交接

把新增来源与消耗交 03，把读取快照与故障记录交 05。交 06 逐题 W/L、触发率、额外行数、P95。若只能靠排序修好、未新增合法来源或净收益不确定，保留关闭，并明确哪种查询值得再试。

回复包含改动文件、根因、修复前后最小输入和实际输出、执行命令、通过与失败数量、未验证项、跨模块依赖和回退步骤。若未解决，交出可重现的最小失败样例，不要仅给完成百分比。
