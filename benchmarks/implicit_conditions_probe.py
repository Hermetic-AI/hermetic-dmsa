"""隐式条件抽取的本地模型探针: 合成夹具上测融合条件键与金标的一致率.

口径: 指标是 ``event_conditions_with``(显式优先融合)输出与金标条件集合的完全一致数,
不是语料级准确率. 夹具为合成消息, N 很小, 只证明「模型抽取 + 确定性校验 + 显式优先」
这条离线链路可跑通, 不声称泛化. 产物无 ``official_score`` 字段, 本地代理指标.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

from dmsa.memory.coding.implicit_conditions import (
    ImplicitConditionExtractor,
    event_conditions_with,
)
from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

DEFAULT_URL = "http://127.0.0.1:11434/api/generate"

# (夹具 ID, 验证消息, 金标条件元组)
FIXTURES: list[tuple[str, str, tuple[tuple[str, str], ...]]] = [
    (
        "implicit_platform",
        "验证：pytest tests/test_cache.py -q: 1 passed\n"
        "这个修复只在 Windows 上验证过，其他平台没跑。",
        (("platform", "windows"),),
    ),
    (
        "implicit_region",
        "验证：pytest tests/test_price.py -q: 2 passed\n这个问题只在 eu 区的账单上观察到。",
        (("region", "eu"),),
    ),
    (
        "explicit_tenant",
        "验证：pytest tests/test_tenant.py -q: 1 passed\n跨租户价格正确",
        (("tenant", "cross"),),
    ),
    (
        "explicit_plus_implicit",
        "验证：pytest -q: 1 passed\n单租户价格正确\n补充：验证环境是 macOS。",
        (("platform", "macos"), ("tenant", "single")),
    ),
    (
        "no_conditions",
        "验证：pytest tests/test_load.py -q: 1 passed\n修复了缓存加载的边界问题。",
        (),
    ),
    (
        "hypothetical_ignored",
        "验证：pytest -q: 1 passed\n猜测如果在 Windows 上可能会失败，未验证。",
        (),
    ),
    (
        "implicit_locale",
        "验证：pytest tests/test_i18n.py -q: 3 passed\n仅在 zh 文案下复现该断言。",
        (("locale", "zh"),),
    ),
    (
        "implicit_two_keys",
        "验证：pytest -q: 1 passed\n只在 Windows 的单租户部署上出现",
        (("platform", "windows"), ("tenant", "single")),
    ),
]


def _complete(model: str, url: str):
    """构造 Ollama /api/generate 的零随机度补全函数."""

    def complete(prompt: str) -> str:
        body = json.dumps(
            {
                "model": model,
                "prompt": prompt,
                "stream": False,
                "think": False,
                "options": {"temperature": 0},
            }
        ).encode("utf8")
        request = Request(url, data=body, headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=600) as response:
            return str(json.load(response)["response"])

    return complete


def main() -> None:
    """逐夹具抽取并对照金标, 结果落盘为本地代理指标产物."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3:32b")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument(
        "--output", default="benchmarks/results/implicit-conditions-probe-1212.json"
    )
    args = parser.parse_args()
    extractor = ImplicitConditionExtractor(_complete(args.model, args.url))
    rows = []
    exact = 0
    for fixture_id, text, gold in FIXTURES:
        try:
            fused = event_conditions_with(text, extractor)
            error = None
        except CodingMemoryValidationError as exc:
            fused, error = (), str(exc)
        match = fused == gold and error is None
        exact += match
        rows.append(
            {
                "id": fixture_id,
                "gold": gold,
                "fused": fused,
                "match": match,
                "error": error,
                "text": text,
            }
        )
        LOG.info(f"probe {fixture_id} match={match} fused={fused} error={error}")
    result = {
        "probe": "implicit-conditions-1212",
        "model": args.model,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "metric": "fused_conditions_exact_match",
        "note": "合成夹具 N=8, 可行性探针, 非语料级准确率; 本地代理指标",
        "exact_match": exact,
        "total": len(FIXTURES),
        "rows": rows,
    }
    path = Path(args.output)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf8")
    LOG.info(f"probe exact_match={exact}/{len(FIXTURES)} -> {path}")


if __name__ == "__main__":
    main()
