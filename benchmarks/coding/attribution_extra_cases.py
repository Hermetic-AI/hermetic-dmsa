"""归因审计的追加反例：专门度量「按包范围回退」这条放宽规则带来的错绑代价.

`benchmarks/coding/attribution_cases.py` 的 `CASES` 保持不变，因此
`benchmarks/results/attribution-audit-1205.json` 仍可按原样复现；本模块只在
`benchmarks/coding/attribution_audit.py --extra` 时并入。

2026-12-13 追加 ``x4``（goal 批）: 机器可读观测行（``actual=expected`` 成对相等）
被判成失败、当场关闭刚建经验卡的场景 —— 见 ``docs/paper-mapping.md`` 判定口径
更正一节。研究议程点名的另两类风险不属于补丁↔测试绑定口径, 各有专属验证:
「恢复记忆改写过去查询」见 ``tests/test_fact_temporal_replay.py`` /
``test_observation_temporal_replay.py``;「失效经验借派生规则复活」见
``tests/test_derived_support.py`` —— 不并入本审计的分母, 如实声明边界。
"""

from __future__ import annotations

from benchmarks.coding.attribution_cases import (
    CACHE_BUG,
    CACHE_TENANT,
    CLICK_CORE,
    Case,
    Message,
    _diff,
)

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
    Case(
        id="x4_machine_observation_condition_pass",
        title="带条件的通过观测行（actual=expected）不得判成失败关掉刚建的卡",
        category="机器可读观测/条件分支",
        turns=(
            (
                Message("user", CACHE_BUG),
                Message(
                    "assistant",
                    CACHE_TENANT
                    + "\n验证：pytest tests/test_cache.py::test_tenant_isolation -q: 1 passed\n"
                    + "metric=load actual=1 expected=1 module=cache",
                ),
            ),
        ),
        truth=(("TENANT_KEY_PATCH", "tests/test_cache.py::test_tenant_isolation"),),
        note=(
            "人工判定: 恰好一张 reported_success 卡, 绑定补丁↔具名测试; 成对相等的"
            "观测行是通过观测（module=cache 是这张卡的条件）, 不得产生虚假失败判定"
            "把卡标成 superseded。2026-12-13 修复 line_verdict 前该场景会产出虚假"
            "失败事件（见 docs/paper-mapping.md 判定口径更正一节）。"
        ),
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py"},
    ),
)
