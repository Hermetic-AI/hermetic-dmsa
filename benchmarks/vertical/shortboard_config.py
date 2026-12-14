"""短板报告的臂名、焦点题型与提示语常量.

独立成模块以避免 ``shortboard.py`` 与渲染层之间的循环导入；``shortboard.py``
重新导出这些名字，外部调用方仍可从 ``benchmarks.vertical.shortboard`` 导入。
"""

from __future__ import annotations

FOCUS_TYPE = "single-session-preference"
DEFAULT_ARM = "hybrid"
BASELINE_ARM = "sparse"
QA_DEFAULT_ARM = "hybrid_evidence"
QA_BASELINE_ARM = "sparse_evidence"
R5_KEY = "recall_any@5"
E2E_KEY = "end_to_end_accuracy"
METRIC_SCOPE = "本地代理指标：无官方成绩，official_score 为 null"
SHORTBOARD_PREFERENCE_KEYS = (
    "task_count",
    "prefer_hit_rate",
    "prefer_hit_rate_scorable_only",
    "avoid_violation_rate",
    "avoid_violation_rate_scorable_only",
)
PREFERENCE_NOTE = (
    "single-session-preference 为偏好题：substring e2e 恒为 0，"
    "该题型以 preference 指标计分，不以 e2e 判断。"
)
