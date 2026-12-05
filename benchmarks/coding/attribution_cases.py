"""字段级归因审计的最小反例集：每个反例都带人工判定的正确绑定。

边界声明：本审计只主张**字段级的"验证测试 ↔ 补丁"绑定**，与 BPMA / AuditEval
（Vidrih 2026, Zenodo 21654958）的**记录级**五类 provenance 查询（origin /
supersession / attribution / belief-at-time / contamination）是不同层级，不可混同。
本文件里的 ground truth 是人工判定的"哪个测试验证了哪次修改"，不是任何系统的输出。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Message:
    """一条来源消息。"""

    role: str
    content: str


@dataclass(frozen=True)
class Case:
    """一个已知归因错配风险的最小反例。"""

    id: str
    title: str
    category: str
    turns: tuple[tuple[Message, ...], ...]
    truth: tuple[tuple[str, str], ...]
    note: str
    patch_markers: dict[str, str] = field(default_factory=dict)


def _diff(path: str, marker: str, before: str, after: str) -> str:
    """生成标准统一 diff 表示的修改。"""
    return (
        f"--- a/{path}\n+++ b/{path}\n@@ -1,3 +1,3 @@\n"
        f" def {marker}():\n-    {before}\n+    {after}\n"
    )


CACHE_TENANT = _diff(
    "src/cache.py",
    "read_cached",
    "return store[key]",
    "return store[(tenant, key)]  # TENANT_KEY_PATCH",
)
CACHE_TTL = _diff(
    "src/cache.py",
    "read_cached",
    "ttl = 5",
    "ttl = 300  # TTL_GUESS_PATCH",
)
THEME_DARK = _diff(
    "src/theme.py",
    "resolve_theme",
    "return 'light'",
    "return 'dark' if flag else 'light'  # DARK_FLAG_PATCH",
)
CLICK_CORE = _diff(
    "src/click/core.py",
    "get_help_record",
    "return None",
    "return self.help_record  # ARGUMENT_HELP_PATCH",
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
TWO_BUGS = "src/cache.py 返回了别的租户的旧值；src/theme.py 忽略了 dark 开关。"
CACHE_BUG = "src/cache.py 返回了别的租户的旧值。"

CASES: tuple[Case, ...] = (
    Case(
        id="ce1_two_files_two_tests",
        title="两个文件各一处修改，两个具名测试各占一行",
        category="多补丁多测试/跨文件/标准 diff",
        turns=(
            (
                Message("user", TWO_BUGS),
                Message("assistant", CACHE_TENANT + "\n" + THEME_DARK),
                Message(
                    "tool",
                    "tests/test_cache.py::test_tenant_isolation PASSED\n"
                    "tests/test_theme.py::test_dark_flag PASSED\n",
                ),
            ),
        ),
        truth=(
            ("TENANT_KEY_PATCH", "tests/test_cache.py::test_tenant_isolation"),
            ("DARK_FLAG_PATCH", "tests/test_theme.py::test_dark_flag"),
        ),
        note="正确绑定应为两张卡，各自补丁配各自测试。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py", "DARK_FLAG_PATCH": "src/theme.py"},
    ),
    Case(
        id="ce2_two_tests_one_line",
        title="同样两处修改，但两个具名测试写在同一行",
        category="多补丁多测试/跨文件/同一行",
        turns=(
            (
                Message("user", TWO_BUGS),
                Message("assistant", CACHE_TENANT + "\n" + THEME_DARK),
                Message(
                    "tool",
                    "tests/test_cache.py::test_tenant_isolation PASSED "
                    "tests/test_theme.py::test_dark_flag PASSED\n",
                ),
            ),
        ),
        truth=(
            ("TENANT_KEY_PATCH", "tests/test_cache.py::test_tenant_isolation"),
            ("DARK_FLAG_PATCH", "tests/test_theme.py::test_dark_flag"),
        ),
        note="人工判定仍应绑定两张卡；同一行两个具名测试是已知的歧义来源。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py", "DARK_FLAG_PATCH": "src/theme.py"},
    ),
    Case(
        id="ce3_same_file_unrelated_test",
        title="一处修改，同一测试文件里一个相关用例和一个无关用例都通过",
        category="含无关测试通过",
        turns=(
            (
                Message("user", CACHE_BUG),
                Message("assistant", CACHE_TENANT),
                Message(
                    "tool",
                    "tests/test_cache.py::test_tenant_isolation PASSED\n"
                    "tests/test_cache.py::test_ttl_expiry PASSED\n",
                ),
            ),
        ),
        truth=(("TENANT_KEY_PATCH", "tests/test_cache.py::test_tenant_isolation"),),
        note="test_ttl_expiry 不验证租户隔离修复，绑到同一补丁即错绑。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py"},
    ),
    Case(
        id="ce4_stale_guess_then_real_fix",
        title="同一路径先猜错再改对，两次修改各有一条测试输出",
        category="同路径多次修改/早期猜测",
        turns=(
            (
                Message("user", CACHE_BUG),
                Message("assistant", "也许是 TTL 太短，先调大。\n" + CACHE_TTL),
                Message("tool", "tests/test_cache.py::test_tenant_isolation FAILED\n"),
                Message("assistant", "真正的原因是 cache key 漏了 tenant。\n" + CACHE_TENANT),
                Message("tool", "tests/test_cache.py::test_tenant_isolation PASSED\n"),
            ),
        ),
        truth=(("TENANT_KEY_PATCH", "tests/test_cache.py::test_tenant_isolation"),),
        note="TTL 猜测不是有效修复，任何绑到 TTL_GUESS_PATCH 的卡都是错绑。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py", "TTL_GUESS_PATCH": "src/cache.py"},
    ),
    Case(
        id="ce5_unnamed_pass_two_pending",
        title="两处待测修改，只有一条匿名通过汇总",
        category="多补丁/匿名测试输出",
        turns=(
            (
                Message("user", TWO_BUGS),
                Message("assistant", CACHE_TENANT + "\n" + THEME_DARK),
                Message("tool", "3 passed in 0.12s\n"),
            ),
        ),
        truth=(),
        note="匿名汇总无法定位到具体补丁，人工判定不应产生任何绑定。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py", "DARK_FLAG_PATCH": "src/theme.py"},
    ),
    Case(
        id="ce6_stem_mismatch_click_style",
        title="测试按功能分文件，源码集中在 core.py",
        category="应绑未绑/跨文件",
        turns=(
            (
                Message("user", "src/click/core.py 的 argument 帮助记录丢失。"),
                Message("assistant", CLICK_CORE),
                Message("tool", "tests/test_arguments.py::test_argument_help PASSED\n"),
            ),
        ),
        truth=(("ARGUMENT_HELP_PATCH", "tests/test_arguments.py::test_argument_help"),),
        note="人工判定该测试确实验证了 core.py 的修改；模块名与测试文件名不对应是已知风险。",
        patch_markers={"ARGUMENT_HELP_PATCH": "src/click/core.py"},
    ),
    Case(
        id="ce7_prediction_only",
        title="只有预测句，没有真实测试结果",
        category="预测句排除",
        turns=(
            (
                Message("user", CACHE_BUG),
                Message("assistant", CACHE_TENANT),
                Message("tool", "tests/test_cache.py::test_tenant_isolation should pass now\n"),
            ),
        ),
        truth=(),
        note="预测句不构成验证证据，人工判定不应产生任何绑定。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py"},
    ),
    Case(
        id="ce8_patch_and_test_split_adds",
        title="补丁与测试分两次写入",
        category="跨请求/多补丁多测试",
        turns=(
            (
                Message("user", CACHE_BUG),
                Message("assistant", CACHE_TENANT),
            ),
            (Message("tool", "tests/test_cache.py::test_tenant_isolation PASSED\n"),),
        ),
        truth=(("TENANT_KEY_PATCH", "tests/test_cache.py::test_tenant_isolation"),),
        note="补丁与验证分属两次 Add，正确绑定仍应成立。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py"},
    ),
    Case(
        id="ce9_unrelated_suite_same_message",
        title="同一条工具消息里既有补丁又有一段无关套件的匿名通过汇总",
        category="含无关测试通过/匿名输出",
        turns=(
            (
                Message("user", CACHE_BUG),
                Message(
                    "tool",
                    CACHE_TENANT + "theme suite: 4 passed in 0.20s\n",
                ),
            ),
        ),
        truth=(),
        note="匿名汇总来自无关套件，人工判定不应把缓存补丁绑到它上面。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py"},
    ),
    Case(
        id="ce10_two_tests_same_patch",
        title="同一处修改被两个具名测试同时验证",
        category="多补丁多测试/同补丁多验证",
        turns=(
            (
                Message("user", CACHE_BUG),
                Message("assistant", CACHE_TENANT),
                Message(
                    "tool",
                    "tests/test_cache.py::test_tenant_isolation PASSED\n"
                    "tests/test_cache.py::test_cross_tenant_leak PASSED\n",
                ),
            ),
        ),
        truth=(
            ("TENANT_KEY_PATCH", "tests/test_cache.py::test_tenant_isolation"),
            ("TENANT_KEY_PATCH", "tests/test_cache.py::test_cross_tenant_leak"),
        ),
        note="两个测试都验证了同一补丁，字段级证据应同时记录两条验证区间。",
        patch_markers={"TENANT_KEY_PATCH": "src/cache.py"},
    ),
)

# 追加反例：专门度量「按包范围回退」这条放宽规则带来的错绑代价。CASES 保持不变，
# 因此 benchmarks/results/attribution-audit-1205.json 仍可按原样复现。
EXTRA_CASES: tuple[Case, ...] = (
    Case(
        id="x1_flat_layout_unrelated_test",
        title="扁平布局下唯一待测修改遇到无关模块的具名测试",
        category="含无关测试通过/扁平布局",
        turns=(
            (
                Message("user", CACHE_BUG),
                Message("assistant", CACHE_TENANT),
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
