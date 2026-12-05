"""在独立临时检出验证候选，拒绝的改动不能污染第二稿或上游判分。"""

import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from benchmarks.coding.branch_repair import branch_variants
from benchmarks.coding.edit_application import apply_edits
from dmsa.errors import DMSAError


class BehaviorCheck:
    """只接受调用方注册的本地检查函数，不从记忆文本执行命令。"""

    def __init__(self, check: Callable[[Path], str], *, branch_mode: str = "off") -> None:
        """检查成功返回空串，涉及行为差异时返回实际观察。"""
        self.check = check
        if branch_mode not in ("off", "explain", "repair"):
            raise DMSAError("unknown branch replay mode")
        self.branch_mode = branch_mode
        self.tried_variants = False
        self.attempts: list[dict[str, str]] = []

    def _trial(
        self, root: Path, sources: dict[str, str], response: str | None, label: str
    ) -> tuple[str, str]:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "candidate"
            shutil.copytree(
                root,
                stage,
                symlinks=True,
                ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"),
            )
            if response is not None:
                status, detail = apply_edits(stage, sources, response)
                if status != "edited":
                    return status, detail
            try:
                detail = self.check(stage)
                result = "mismatch" if detail else "passed"
            except (DMSAError, subprocess.TimeoutExpired) as exc:
                result, detail = "unavailable", str(exc)[:350]
        self.attempts.append({"trial": label, "status": result, "observation": detail})
        return result, detail

    def apply(self, root: Path, sources: dict[str, str], response: str) -> tuple[str, str]:
        """只提交通过重放的编辑；两种局部替换必须有唯一且可复验的胜者。"""
        status, difference = self._trial(root, sources, response, "model")
        if status == "passed":
            return apply_edits(root, sources, response)
        if status == "unavailable":
            return "behavior_mismatch", difference
        if status != "mismatch":
            return status, difference
        if self.branch_mode == "off":
            return "behavior_mismatch", difference
        reason, variants = branch_variants(root, response)
        feedback = " ".join(filter(None, (reason, difference)))
        if self.branch_mode == "repair" and variants and not self.tried_variants:
            self.tried_variants = True
            if self._trial(root, sources, None, "parent") != ("mismatch", difference):
                return "behavior_mismatch", feedback
            winners = []
            for label, variant in variants.items():
                outcome, _ = self._trial(root, sources, variant, label)
                if outcome == "passed":
                    winners.append(variant)
                elif outcome != "mismatch":
                    return "behavior_mismatch", feedback
            if (
                len(winners) == 1
                and self._trial(root, sources, winners[0], "confirm")[0] == "passed"
            ):
                return apply_edits(root, sources, winners[0])
        return "behavior_mismatch", feedback
