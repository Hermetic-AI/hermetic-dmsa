"""用父版先验通过的旧测试保护通用补丁回放。"""

import re
from pathlib import Path

from benchmarks.coding.public_cases import git, independent_tests
from benchmarks.coding.regression_feedback import regression_feedback
from dmsa.errors import DMSAError


class OldTestGuard:
    """只执行调用方明确指定且父版通过的测试节点。"""

    def __init__(self, repo: Path, revision: str, parent: Path, nodes: list[str]) -> None:
        """在候选生成前核验每个测试节点。"""
        if not nodes or len(set(nodes)) != len(nodes):
            raise DMSAError("old test nodes must be nonempty and unique")
        self.repo, self.revision, self.nodes = repo, revision, tuple(nodes)
        for node in self.nodes:
            code, _ = independent_tests(repo, revision, parent, [node])
            if code != 0:
                raise DMSAError("old test baseline unavailable or failing: " + node)

    def __call__(self, root: Path) -> str:
        """候选失败必须重复，能核对断言时返回精确反馈。"""
        for node in self.nodes:
            code, trace = independent_tests(self.repo, self.revision, root, [node], trace=True)
            if code == 0:
                continue
            again, second_trace = independent_tests(
                self.repo, self.revision, root, [node], trace=True
            )
            if code != 1 or again != 1:
                raise DMSAError("old test result unavailable or unstable: " + node)
            trace = "\n".join(trace.splitlines())
            second_trace = "\n".join(second_trace.splitlines())
            path = node.partition("::")[0]
            source = git(self.repo, "show", self.revision + ":" + path).decode("utf8")
            witness = regression_feedback(node, source, trace)
            if witness:
                return (
                    f"Old test regressed: {node}:{witness['line']} "
                    f"{witness['assertion']} Observed: {witness['observed']}"
                )
            errors = set(
                re.findall(r"^E[ \t]+([\w.]+(?:Error|Exception): [^\r\n]{1,180})$", trace, re.M)
            )
            repeated = set(
                re.findall(
                    r"^E[ \t]+([\w.]+(?:Error|Exception): [^\r\n]{1,180})$", second_trace, re.M
                )
            )
            if len(errors) == 1 and errors == repeated:
                return "Old test regressed: " + node + " Observed: " + next(iter(errors))
            return "Old test regressed: " + node
        return ""
