# Agent 开发任务书 · 04 原始证据定位

第二轮 D7–D10 · 中等难度 · 熟悉文本位置、跨片拼接与边界用例。目标是压缩后仍能核实原意。

[总计划](../1215创新完善与开发计划.md) · [原设计](../design/04-span.md) · [上轮任务书](../prompts/04-span.md) · [本轮复现](reproduce.md) · [证据](../../../../docs/note/1214创新方向/plan-1215/evidence.json)

## 可直接发给编辑器的任务

你负责 Hermetic-DMSA 的 04 原始证据定位。在项目目录 `F:/Jensen/code/agent-memory/hermetic-dmsa` 工作。先读本项目约束、最新代码和本任务的失败用例，核对当前改动是否已修复。已修复就补回归保护并说明证据。保留其他 Agent 的工作，避免同时编辑同一文件。

维持外部只需 Add/Search，禁止新增必填字段、依赖外部任务反馈或环境感知。只用临时库与模拟适配器，不接真实模型，不改默认策略，不改论文库，不读取封存题。不得把内部夹具的结果说成双接口效果。

**改动范围**　src/dmsa/memory/ 下列模块及对应测试。可增加本方向专属测试。共享入口 search_flow.py、storage_write.py、models.py、配置和数据库迁移只交接口需求，由 05 集成。评测和金标归 06。

[kernel/support_locate.py](../../../../src/dmsa/memory/kernel/support_locate.py) · [kernel/source_span.py](../../../../src/dmsa/memory/kernel/source_span.py) · [kernel/span_boundaries.py](../../../../src/dmsa/memory/kernel/span_boundaries.py) · [kernel/span_segments.py](../../../../src/dmsa/memory/kernel/span_segments.py) · [kernel/span_expand.py](../../../../src/dmsa/memory/kernel/span_expand.py) · [kernel/span_types.py](../../../../src/dmsa/memory/kernel/span_types.py)

### 开发顺序

1. 复现 D1。将“2025 年 4 月 500 元”和“2026 年 4 月 650 元”放在同段，问 2026 年。先调试定位函数，再用超过实际定位阈值的原文经 Add/Search 回放。短片未触发与长片取错要分开。
2. 日期、章节、实体、数值、单位和否定语联合定位。重复命中先消歧。保留上文标题、跨片条件和下文例外，禁止跨用户、版本或已撤销片段拼接。不要默认第一个匹配正确。
3. 归一化文本与原文保留位置映射，区间按 Python 字符左闭右开。绑定入库时来源与版本摘要，读取时独立校验。摘要缺失、版本变化或无权获取上下文时保守降级，不能用当前切片自证。
4. 向 03 提供短、长、无法安全缩短三个选择及原因。标注不可单独截断的限制语并返回准确长度。新增原件读取需求交给 05 统一管控。

### 必测用例

- 两段倒序、同年不同月、同月不同主体、同金额不同币种、同一表号多版本。
- 599/600/601 字、CRLF、中文全角、组合字符、表情与归一化前后变长。逐一验证原文切片等于交付的原文部分。
- “培训除外”在下片，“北京四月”在上片，去掉任一处就会改变适用结论。另放一段无权读取的相邻材料。
- 比较全文、固定窗口、当前定位与新方案。计来源正确率、区间准确率、必要限定共同交付、字符、token 和额外读取。

### 起步测试

在 hermetic-dmsa 目录执行。以下只覆盖已有部分，新增测试须一并运行。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
& .\.venv\Scripts\python.exe -B -m pytest -q tests/test_source_span.py tests/test_span_integration.py tests/test_span_symbols_budget.py tests/test_span_wiring.py
```

### 验收与交接

交给 03 合法区间、限制语与渲染成本，交给 05 版本校验与缺原件的回退约定。硬门槛为定向例零跨权限、零错版和零关键限定丢失。开发集的 18.3% 字符节省仅作历史对照。新方案需按相同有效响应复验。

回复包含改动文件、根因、修复前后最小输入和实际输出、执行命令、通过与失败数量、未验证项、跨模块依赖和回退步骤。若未解决，交出可重现的最小失败样例，不要仅给完成百分比。
