"""归因审计的追加反例：专门度量「按包范围回退」这条放宽规则带来的错绑代价。

`benchmarks/coding/attribution_cases.py` 的 `CASES` 保持不变，因此
`benchmarks/results/attribution-audit-1205.json` 仍可按原样复现；本模块只在
`benchmarks/coding/attribution_audit.py --extra` 时并入。
"""

from __future__ import annotations

from benchmarks.coding.attribution_cases import CACHE_BUG, CLICK_CORE, Case, Message, _diff

CLICK_DECORATORS = _diff(
    "src/click/decorators.py",
    "help_option",
    "return None",
    "return decorator  # DECORATOR_HELP_PATCH",
)
PACKAGED_CACHE = _diff(
    "src/pkg/cache.py",
    "read_cached",
    "return store[key]",
    "return store[(tenant, key)]  # PACKAGED_TENANT_PATCH",
)

EXTRA_CASES: tuple[Case, ...] = (
    Case(
        id="x1_flat_layout_unrelated_test",
        title="扁平布局下唯一待测修改遇到无关模块的具名测试",
        category="含无关测试通过/扁平布局",
        turns=(
            (
                Message("user", CACHE_BUG),
                Message("assistant", "--- a/src/cache.py\n+++ b/src/cache.py\n@@ -1,3 +1,3 @@\n"
                         " def read_cached():\n-    return store[key]\n"
                         "+    return store[(tenant, key)]  # TENANT_KEY_PATCH\n"),
                Message("tool", "tests/test_theme.py::test_dark_flag PASSED\n"),
            ),
        ),
        truth=(),
        note="扁平布局没有包信息可回退，人工判定不应绑定。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py"},
    ),
    Case(
        id="x2_packaged_unrelated_test",
        title="包内模块遇到无关模块的具名测试（放宽规则的已知代价）",
        category="含无关测试通过/包内回退",
        turns=(
            (
                Message("user", "src/pkg/cache.py 返回了别的租户的旧值。"),
                Message("assistant", PACKAGED_CACHE),
                Message("tool", "tests/test_theme.py::test_dark_flag PASSED\n"),
            ),
        ),
        truth=(),
        note="包范围回退无法区分同包外的无关测试，人工判定不应绑定；这是放宽规则的代价。",
        patch_markers={"PACKAGED_TENANT_PATCH": "src/pkg/cache.py"},
    ),
    Case(
        id="x3_packaged_two_pending_ambiguous",
        title="包内两处待测修改，只有一条具名测试输出",
        category="多补丁/包内回退歧义",
        turns=(
            (
                Message("user", "src/click/core.py 与 src/click/decorators.py 的帮助记录都丢了。"),
                Message("assistant", CLICK_CORE + "\n" + CLICK_DECORATORS),
                Message("tool", "tests/test_arguments.py::test_argument_help PASSED\n"),
            ),
        ),
        truth=(("ARGUMENT_HELP_PATCH", "tests/test_arguments.py::test_argument_help"),),
        note="两处修改同属一个包，回退强度相同，人工判定仍应绑定到 core.py，但路径级无法区分。",
        patch_markers={
            "ARGUMENT_HELP_PATCH": "src/click/core.py",
            "DECORATOR_HELP_PATCH": "src/click/decorators.py",
        },
    ),
)
