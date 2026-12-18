# Agent 开发任务书 · 06 反事实评测与独立验收

第一轮 D1–D6，D13–D15 由独立会话复验 · 中高难度 · 需要理解成对试验、分母和统计隔离。

[总计划](../1215创新完善与开发计划.md) · [原设计](../design/06-eval.md) · [上轮任务书](../prompts/06-eval.md) · [本轮复现](reproduce.md) · [证据](../../../../docs/note/1214创新方向/plan-1215/evidence.json)

## 可直接发给编辑器的任务

你负责 Hermetic-DMSA 的 06 反事实评测与独立验收。在项目目录 `F:/Jensen/code/agent-memory/hermetic-dmsa` 工作。先读本项目约束、最新代码和本任务的失败用例，核对当前改动是否已修复。已修复就补回归保护并说明证据。保留其他 Agent 的工作，避免同时编辑同一文件。

维持外部只需 Add/Search，禁止新增必填字段、依赖外部任务反馈或环境感知。只用临时库与模拟适配器，不接真实模型，不改默认策略，不改论文库，不读取封存题。不得把内部夹具的结果说成双接口效果。

**改动范围**　benchmarks/memory_api/ 下列模块及对应测试。可增加本方向专属测试。允许在同目录新增 V2 用例和裁判测试。旧记录和旧答案只读。

[judge.py](../../../../benchmarks/memory_api/judge.py) · [metrics.py](../../../../benchmarks/memory_api/metrics.py) · [metrics_extra.py](../../../../benchmarks/memory_api/metrics_extra.py) · [compare.py](../../../../benchmarks/memory_api/compare.py) · [verdicts.py](../../../../benchmarks/memory_api/verdicts.py) · [arms.py](../../../../benchmarks/memory_api/arms.py) · [cli_run.py](../../../../benchmarks/memory_api/cli_run.py) · [replay.py](../../../../benchmarks/memory_api/replay.py) · [corpus.py](../../../../benchmarks/memory_api/corpus.py) · [spec.py](../../../../benchmarks/memory_api/spec.py) · [relation.py](../../../../benchmarks/memory_api/relation.py)

### 开发顺序

1. 先冻结 V1 的代码摘要、配置、题目、预期、原始记录与裁判。复现 F1、F2。每个运行从冻结输入生成预期操作清单，校验两侧顺序、次数、请求摘要、配置、Add 成功和 Search 状态。缺失、重复、错侧、错组、未执行不能拿到可比较成绩。
2. 结构化拆分已知来源头和正文。保护正文方括号与“仅历史”“有争议”等真实语义。数字按完整值、单位、时间和上下文校验。拒答必须符合事先标注的允许条件。覆盖分母来自必要组定义，空结果或错误不能变成满覆盖。
3. 版本化修订 cf-sets-crowded-budget，分别考干扰不变和生效范围改变。明确主指标与每侧必要组、禁止组、可接受替代组和关系。先由独立审核者核对，禁止按产品输出倒推预期。保留 V1。
4. 每组启动前显式覆写五个开关，结束恢复。每侧独立建临时库，记录实际策略。按同一记录 V1/V2 双判，再对新代码复跑。报告首条正确、整列过期、组完整、错误率、未决率、每题 W/L 与资源消耗。

### 必测用例

- 正文 19 日、来源头含 12，正文空但头含 19，正文 119th、19 元、19 日、正文自带括号、引用历史日期但明确已作废。
- 必要证据两组均空、HTTP 错误、左右缺一侧、只保留一次右侧 Search、重复 Add、失败 Add、配置相混和记录倒序。错误不得获得满覆盖或有效通过。
- 单侧完全正确但关系不成立，题目要求不变却两侧值冲突，无答案题与原本可回答却留空题。
- 已见题仅作回归。不得在开发时查看交接种子 20261215 或用其调参。验收前核对使用记录，另构造独立的新题族。

### 起步测试

在 hermetic-dmsa 目录执行。题库缺失时先按复测说明在隔离副本重建。以下只覆盖已有部分，新增测试须一并运行。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
& .\.venv\Scripts\python.exe -B -m pytest -q tests/test_memory_api_judge.py
```

### 验收与交接

交付 V1/V2 差异清单、负例与正例测试、生成与重放命令、分母和缺失原因、冻结清单及逐题差异。独立复验者只在冻结后打开新题，按题族配对分析。官方成绩未知时保持 null。严禁修改产品代码补分。

回复包含改动文件、根因、修复前后最小输入和实际输出、执行命令、通过与失败数量、未验证项、跨模块依赖和回退步骤。若未解决，交出可重现的最小失败样例，不要仅给完成百分比。
