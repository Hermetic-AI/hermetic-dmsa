"""评测运行索引与本地代理指标榜单接口（只读）。"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable, with_official_badge
from dmsa.console.services import eval_artifact
from dmsa.console.services.eval_index import ResultIndex


def _haystack(summary: dict[str, Any]) -> str:
    """把摘要拼成用于关键字检索的小写文本。"""
    metadata = summary.get("run_metadata")
    headline = summary.get("headline")
    parts = [
        str(summary.get("run_id", "")),
        str(summary.get("file", "")),
        str(summary.get("kind", "")),
        str(summary.get("evaluation_type", "")),
        json.dumps(metadata, ensure_ascii=False, default=str) if isinstance(metadata, dict) else "",
        " ".join(str(key) for key in headline) if isinstance(headline, dict) else "",
    ]
    return " ".join(parts).lower()


def _matches(
    index: ResultIndex,
    summary: dict[str, Any],
    kind: str,
    evaluation_type: str,
    keyword: str,
) -> bool:
    """判断摘要是否满足筛选条件；空条件表示不过滤。"""
    if kind and summary.get("kind") != kind:
        return False
    if evaluation_type and eval_artifact.resolve_evaluation_type(index, summary) != evaluation_type:
        return False
    return not keyword or keyword.lower() in _haystack(summary)


def build_router(state: AppState) -> APIRouter:
    """构造评测索引路由。"""
    router = APIRouter(tags=["eval"], dependencies=[Depends(state.security.read)])

    @router.get("/eval/runs")
    def list_runs(kind: str = "", evaluation_type: str = "", q: str = "") -> dict[str, Any]:
        """返回评测运行摘要，按修改时间倒序，可按类型与关键字筛选。"""
        index = state.results()
        runs = [
            summary
            for summary in index.runs()
            if _matches(index, summary, kind, evaluation_type, q.strip())
        ]
        body: dict[str, Any] = jsonable(
            {
                "runs": runs,
                "count": len(runs),
                "filters": {"kind": kind, "evaluation_type": evaluation_type, "q": q},
            }
        )
        return with_official_badge(body)

    @router.get("/eval/leaderboard")
    def get_leaderboard(metric: str = "", evaluation_type: str = "") -> dict[str, Any]:
        """返回按指标排序的本地代理指标榜单；永远不是官方成绩。

        未知指标返回 400；缺少该指标的运行全部出现在 ``unranked`` 里。
        """
        board: dict[str, Any] = jsonable(state.results().leaderboard(metric, evaluation_type))
        return with_official_badge(board)

    return router
