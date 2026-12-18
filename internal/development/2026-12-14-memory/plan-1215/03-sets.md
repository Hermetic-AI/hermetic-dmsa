# Agent 开发任务书 · 03 完整证据组合

第二轮 D7–D10 · 很高难度 · 需要会约束优化和穷举验证的 Agent。目标是在实际响应里保住一整套有效证据。

[总计划](../1215创新完善与开发计划.md) · [原设计](../design/03-sets.md) · [上轮任务书](../prompts/03-sets.md) · [本轮复现](reproduce.md) · [证据](../../../../docs/note/1214创新方向/plan-1215/evidence.json)

## 可直接发给编辑器的任务

你负责 Hermetic-DMSA 的 03 完整证据组合。在项目目录 `F:/Jensen/code/agent-memory/hermetic-dmsa` 工作。先读本项目约束、最新代码和本任务的失败用例，核对当前改动是否已修复。已修复就补回归保护并说明证据。保留其他 Agent 的工作，避免同时编辑同一文件。

维持外部只需 Add/Search，禁止新增必填字段、依赖外部任务反馈或环境感知。只用临时库与模拟适配器，不接真实模型，不改默认策略，不改论文库，不读取封存题。不得把内部夹具的结果说成双接口效果。

**改动范围**　src/dmsa/memory/ 下列模块及对应测试。可增加本方向专属测试。共享入口 search_flow.py、storage_write.py、models.py、配置和数据库迁移只交接口需求，由 05 集成。评测和金标归 06。

[kernel/support_sets.py](../../../../src/dmsa/memory/kernel/support_sets.py) · [kernel/support_spec_lexicon.py](../../../../src/dmsa/memory/kernel/support_spec_lexicon.py) · [kernel/evidence_text.py](../../../../src/dmsa/memory/kernel/evidence_text.py) · [kernel/evidence_groups.py](../../../../src/dmsa/memory/kernel/evidence_groups.py) · [kernel/evidence_exact.py](../../../../src/dmsa/memory/kernel/evidence_exact.py) · [kernel/evidence_choice.py](../../../../src/dmsa/memory/kernel/evidence_choice.py) · [kernel/evidence_render.py](../../../../src/dmsa/memory/kernel/evidence_render.py) · [coding/evidence_pack.py](../../../../src/dmsa/memory/coding/evidence_pack.py)

### 开发顺序

1. 核实 cf-sets-complementary 已恢复的保护案例。复现 C1、C2，不要再按单一“特殊”词调整权重。核对“已召回”“计划放入”“真正返回”三个集合。
2. 把主题提示与可作答要素分开。数值、单位、范围、主体、版本须同时对齐。英文按词边界处理，中文要支持无空格金额。保留“待定”“不适用”等有含义的未知状态。
3. 复用现有组求解与小池精确算法，另写独立小池枚举作验证。先求可行组，再在真实长度、top_k 和 token 内选收益最高的组。对同一片段的重叠区间去重，组间可替代，组内缺一不可。固定同分顺序。
4. 所有新增前提通过同一授权与时间检查，消费改写和限定说明。检查 _registered 的 valid_at 传递。接入 04 的多个长度方案，在最终渲染后再核对组成员与必要限制，禁止简单截断。

### 必测用例

- “上限待定”不能满足已知数值，“650元”可提供金额但不能独自证明适用北京。unlimited 和 commonly 不应命中 limit 或 only。
- 三个位置可放结论和两个必要前提，混入公司卡干扰。预算减一时须选择更短替代组或保留明确缺口。不要让干扰项挤掉前提后仍交付确定结论。
- 同一片段包含已失效的句子和当前句子。作为首轮、补查、补前提三种来源时只能交付合法区间。
- 固定候选池比较逐条排序、覆盖贪心、整组选取和小池最优。另跑真实 HTTP 样例，注明哪些情形需要内部登记依据。

### 起步测试

在 hermetic-dmsa 目录执行。以下只覆盖已有部分，新增测试须一并运行。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
& .\.venv\Scripts\python.exe -B -m pytest -q tests/test_evidence_sets.py tests/test_evidence_integration.py tests/test_evidence_render.py tests/test_support_groups.py tests/test_support_spec_lexicon.py
```

### 验收与交接

04 提供原文区间和实际成本，02 提供额外来源，05 合并入口。给 06 交选中组、最终可见组和小池最优差距。验收要求可行小例完整、不可行不误导、零越界、旧关键金额保护例通过。不得通过修改 cf-sets-crowded-budget 的答案解决产品问题。

回复包含改动文件、根因、修复前后最小输入和实际输出、执行命令、通过与失败数量、未验证项、跨模块依赖和回退步骤。若未解决，交出可重现的最小失败样例，不要仅给完成百分比。
