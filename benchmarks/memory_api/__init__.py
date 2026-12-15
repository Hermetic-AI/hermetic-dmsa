"""反事实评测框架（方向 06）。

独立、可复现、可扩展的记忆系统评测框架: 用真实 ``POST /add`` 与
``POST /search`` 回放成对题目, 由独立评分器判定「该保持时保持、该改变时
改变」, 并给出可重算的指标与逐条原始记录。

模块划分:

* :mod:`benchmarks.memory_api.spec` —— 输入与答案分离的数据结构与校验;
* :mod:`benchmarks.memory_api.corpus` —— 反事实题库构造;
* :mod:`benchmarks.memory_api.diagnostic` —— 归档诊断样例与评分器对照夹具;
* :mod:`benchmarks.memory_api.factors` —— 「只差一个因素」的机械核对;
* :mod:`benchmarks.memory_api.replay` —— HTTP 回放引擎;
* :mod:`benchmarks.memory_api.judge` —— 独立评分器;
* :mod:`benchmarks.memory_api.metrics` —— 指标与实验组对照;
* :mod:`benchmarks.memory_api.arms` —— 实验分组与可用性判定;
* :mod:`benchmarks.memory_api.baseline` —— 基线冻结;
* :mod:`benchmarks.memory_api.report` —— 报告落盘;
* :mod:`benchmarks.memory_api.cli` —— 命令行编排。
"""

from __future__ import annotations

from benchmarks.memory_api.errors import (
    MemoryApiCaseError,
    MemoryApiEvalError,
    MemoryApiGoldError,
    MemoryApiReplayError,
)
from benchmarks.memory_api.judge import CaseVerdict, ProbeVerdict, judge_case, judge_probe
from benchmarks.memory_api.metrics import Metric, compare_runs, compute_metrics
from benchmarks.memory_api.spec import (
    CaseGold,
    CaseSpec,
    ProbeGold,
    SideGold,
    SideSpec,
    load_cases,
    load_gold,
    match_gold,
)

__all__ = [
    "CaseGold",
    "CaseSpec",
    "CaseVerdict",
    "MemoryApiCaseError",
    "MemoryApiEvalError",
    "MemoryApiGoldError",
    "MemoryApiReplayError",
    "Metric",
    "ProbeGold",
    "ProbeVerdict",
    "SideGold",
    "SideSpec",
    "compare_runs",
    "compute_metrics",
    "judge_case",
    "judge_probe",
    "load_cases",
    "load_gold",
    "match_gold",
]
