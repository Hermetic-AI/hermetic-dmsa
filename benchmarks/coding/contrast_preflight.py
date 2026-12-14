"""对照有效性预检: 两臂回放是否真的改变了模型看到的输入（方案 §2.2）.

方案核验发现: 七开关真实历史回放里, 五个开关单独开启时 0/134 全维度无变化;
留出 12 对的两臂证据哈希与提示哈希完全相同 —— 这些配置「未形成有效对照」,
在其上消耗解题器生成预算没有意义, 应当暂停并先查写入/召回/选择/装包.

本模块把人工核验口径固化为机器检查。对每个样本分别跑两臂检索, 逐项测量:

- ``candidate_changes``: top-K 命中 ID 集合变化（候选变化）;
- ``order_changes``: ID 集合相同但顺序变化（召回同、排序不同）;
- ``body_changes``: 拼接证据正文变化（历史链改正文不改 ID 的情形只能在这里暴露）;
- ``lead_window_changes``: 前 ``lead_chars`` 字符变化（只用于定位差异是否进入提示头部,
  不代替真实 token 口径）;
- ``token_ratio``: 候选臂/基线臂的交付 token 比（预算合规参考）.

``triggered`` = 任一维度变化; 全组未触发时 ``verdict="no_effective_contrast"`` 且
``stop_expensive_generation=True``。开关是否可触发的先验（可触发数）由调用方经
``eligible`` 谓词提供; 缺省视为全部可触发, 摘要如实标注 ``eligibility="unknown"``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from dmsa.errors import DMSAError

DEFAULT_LEAD_CHARS = 512
_NO_CONTRAST = "no_effective_contrast"
_CONTRAST = "effective_contrast"


class SearchableMemory(Protocol):
    """回放预检需要的最小检索接口（CodingMemory 满足）."""

    def search(
        self, query: str, user_id: str, top_k: int, policy: Any, repo: str = ""
    ) -> Sequence[Any]:
        """按策略检索并返回带 id/content 的命中序列."""
        ...


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def compare_hits(
    baseline_hits: Sequence[Any],
    candidate_hits: Sequence[Any],
    *,
    lead_chars: int = DEFAULT_LEAD_CHARS,
) -> dict[str, Any]:
    """比较一个样本两臂的命中序列, 返回逐维度变化标记与正文摘要哈希."""
    baseline_ids = [str(hit.id) for hit in baseline_hits]
    candidate_ids = [str(hit.id) for hit in candidate_hits]
    baseline_text = "\n".join(str(hit.content) for hit in baseline_hits)
    candidate_text = "\n".join(str(hit.content) for hit in candidate_hits)
    id_set_changed = set(baseline_ids) != set(candidate_ids)
    order_changed = (not id_set_changed) and baseline_ids != candidate_ids
    body_changed = baseline_text != candidate_text
    lead_changed = (
        baseline_text[:lead_chars] != candidate_text[:lead_chars]
        if lead_chars > 0
        else False
    )
    return {
        "id_set_changed": id_set_changed,
        "order_changed": order_changed,
        "body_changed": body_changed,
        "lead_window_changed": lead_changed,
        "baseline_evidence_sha256": _digest(baseline_text),
        "candidate_evidence_sha256": _digest(candidate_text),
        "baseline_tokens_proxy": max(1, len(baseline_text) // 4),
        "candidate_tokens_proxy": max(1, len(candidate_text) // 4),
        "triggered": id_set_changed or order_changed or body_changed,
    }


def preflight(
    memory: SearchableMemory,
    cases: Sequence[Any],
    baseline_policy: Any,
    candidate_policy: Any,
    *,
    top_k: int,
    lead_chars: int = DEFAULT_LEAD_CHARS,
    eligible: Callable[[Any], bool] | None = None,
) -> dict[str, Any]:
    """对一组回放样本逐个比较两臂输入, 返回对照有效性报告.

    ``cases`` 是带 ``case_id``/``user_id``/``query`` 的样本对象
    （``dmsa.gradient.replay_models.ReplayCase`` 满足）。任一样本抛错时中止,
    不产出部分报告（预检必须在消耗生成预算前给出完整结论）。
    """
    if not cases:
        raise DMSAError("preflight requires at least one case")
    per_case: list[dict[str, Any]] = []
    for case in cases:
        user, _, repo = str(case.user_id).partition("#")
        baseline_hits = memory.search(str(case.query), user, top_k, baseline_policy, repo=repo)
        candidate_hits = memory.search(str(case.query), user, top_k, candidate_policy, repo=repo)
        row = compare_hits(baseline_hits, candidate_hits, lead_chars=lead_chars)
        row["case_id"] = str(case.case_id)
        row["eligible"] = bool(eligible(case)) if eligible else True
        per_case.append(row)
    eligible_rows = [row for row in per_case if row["eligible"]]
    return {
        "n_cases": len(per_case),
        "eligibility": "provided" if eligible else "unknown_all_eligible",
        "n_eligible": len(eligible_rows),
        "n_triggered": sum(1 for row in eligible_rows if row["triggered"]),
        "candidate_changes": sum(1 for row in eligible_rows if row["id_set_changed"]),
        "order_changes": sum(1 for row in eligible_rows if row["order_changed"]),
        "body_changes": sum(1 for row in eligible_rows if row["body_changed"]),
        "lead_window_changes": sum(1 for row in eligible_rows if row["lead_window_changed"]),
        "token_ratio_min": min(
            (row["candidate_tokens_proxy"] / row["baseline_tokens_proxy"] for row in eligible_rows),
            default=1.0,
        ),
        "token_ratio_max": max(
            (row["candidate_tokens_proxy"] / row["baseline_tokens_proxy"] for row in eligible_rows),
            default=1.0,
        ),
        "verdict": (
            _CONTRAST
            if any(row["triggered"] for row in eligible_rows)
            else _NO_CONTRAST
        ),
        "stop_expensive_generation": not any(row["triggered"] for row in eligible_rows),
        "cases": per_case,
    }
