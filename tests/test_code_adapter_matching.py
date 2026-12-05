"""补丁与验证测试的绑定强度：严格口径、包范围回退与拒绝条件."""

from __future__ import annotations

from dmsa.memory.adapters.code import match_rank, matches_test
from dmsa.memory.adapters.verification import verdicts
from dmsa.memory.coding.models import SourceMessage


def _diff(path: str, marker: str) -> str:
    """构造一段带路径的统一 diff."""
    return (
        f"--- a/{path}\n+++ b/{path}\n@@ -1,3 +1,3 @@\n"
        f" def {marker}():\n-    return None\n+    return 1\n"
    )


def test_filename_correspondence_is_the_strongest_rank() -> None:
    """正常路径：测试文件名对应被改模块时给最高强度，严格口径同时成立."""
    assert match_rank("tests/test_cache.py::test_x", "src/cache.py") == 2
    assert match_rank("tests/cache_test.py::test_x", "src/cache.py") == 2
    assert match_rank("src/pkg/test_cache.py", "src/pkg/cache.py") == 2
    assert matches_test("tests/test_cache.py", "src/cache.py")


def test_package_fallback_needs_a_packaged_module_and_a_bare_test_path() -> None:
    """边界：只有包内模块遇到不带包信息的测试路径时才回退到强度 1."""
    assert match_rank("tests/test_arguments.py::test_x", "src/click/core.py") == 1
    assert match_rank("tests/test_theme.py::test_x", "src/cache.py") == 0
    assert match_rank("tests/unit/test_arguments.py::test_x", "src/click/core.py") == 0


def test_same_stem_in_another_package_is_rejected() -> None:
    """异常路径：同名但跨包的测试不能绑定."""
    assert match_rank("tests/other/test_cache.py::test_x", "src/pkg/cache.py") == 0
    assert not matches_test("tests/other/test_cache.py", "src/pkg/cache.py")


def test_strong_match_wins_over_package_fallback() -> None:
    """边界：同一行具名测试同时命中强绑定与包回退时，必须取强绑定."""
    messages = (
        SourceMessage("user", "两处修改都需要修。"),
        SourceMessage(
            "assistant",
            _diff("src/click/core.py", "core") + _diff("src/click/options.py", "opt"),
        ),
        SourceMessage("tool", "tests/test_options.py::test_help PASSED\n"),
    )
    found = list(verdicts(messages))
    assert len(found) == 1
    assert found[0].patch.path == "src/click/options.py"
    assert found[0].passed


def test_package_fallback_needs_a_single_candidate() -> None:
    """异常路径：包内两处修改都只有回退强度时不得产生验证绑定."""
    messages = (
        SourceMessage("user", "两处修改都需要修。"),
        SourceMessage(
            "assistant",
            _diff("src/click/core.py", "core") + _diff("src/click/decorators.py", "deco"),
        ),
        SourceMessage("tool", "tests/test_arguments.py::test_argument_help PASSED\n"),
    )
    assert list(verdicts(messages)) == []
