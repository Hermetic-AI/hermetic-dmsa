"""条件化冲突分支: 同条件互斥才冲突, 不同条件并存为分支."""

from __future__ import annotations

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.conditional_branch import active_branches, event_conditions
from dmsa.memory.coding.episode_store import REL_SUPERSEDED_BY
from dmsa.memory.coding.episodes import SUPERSEDED_OUTCOME

_PATCH = "```python path=tests/test_cache.py\ndef test_load():\n    assert load_cache()\n```"
_FIXED = "```python path=tests/test_cache.py\ndef test_load():\n    assert load_cache(1)\n```"
# 重试时换了写法的修复: 与初版差异足够大, 不会被写入准入门控判成重复。
_RETRY = (
    "```python path=tests/test_cache.py\n"
    "def test_load():\n"
    "    handle = connect(url=os.environ['CACHE_URL'])\n"
    "    assert handle.fetch('k', timeout=30).revision > 0\n"
    "```"
)
_PASSED = "验证：pytest tests/test_cache.py::test_load -q: 1 passed"
_FAILED = "tests/test_cache.py::test_load FAILED"
# 口述条件句可被观测抽取器识别, 但不命中判定行规则, 不产生额外验证事件.
_TENANT = {"single": "单租户", "cross": "跨租户"}


def _spoken(tenant: str, state: str) -> str:
    return f"{_TENANT[tenant]}价格{state}"


def _first_patch_turn(tenant: str | None) -> list[SourceMessage]:
    tail = "" if tenant is None else f"\n{_spoken(tenant, '正确')}"
    return [
        SourceMessage("user", "tests/test_cache.py 的 test_load 失败，需要修复缓存。"),
        SourceMessage("assistant", f"修复：\n{_PATCH}\n{_PASSED}{tail}"),
    ]


def _refute_and_fix(tenant: str | None) -> list[SourceMessage]:
    if tenant is None:
        return [
            SourceMessage("tool", "tests/test_cache.py::test_load FAILED"),
            SourceMessage("assistant", f"修复：\n{_FIXED}\n{_PASSED}"),
        ]
    return [
        SourceMessage("tool", f"tests/test_cache.py::test_load FAILED\n{_spoken(tenant, '错误')}"),
        SourceMessage("assistant", f"修复：\n{_FIXED}\n{_PASSED}\n{_spoken(tenant, '正确')}"),
    ]


def _cards(mem: CodingMemory) -> list[dict]:
    return [row for row in mem.store.rows("u") if row["role"] == "episode"]


def test_event_conditions_extract_and_normalize() -> None:
    """条件从显式观测行确定性抽取, 顺序稳定; 同键异值回退无条件."""
    assert event_conditions(_spoken("cross", "错误")) == (("tenant", "cross"),)
    merged = f"{_spoken('single', '正确')}\nregion=eu metric=x actual=1 expected=1"
    assert event_conditions(merged) == (("region", "eu"), ("tenant", "single"))
    ambiguous = f"{_spoken('single', '正确')}\n{_spoken('cross', '错误')}"
    assert event_conditions(ambiguous) == ()
    assert event_conditions("tests/test_cache.py::test_load FAILED") == ()


def test_different_conditions_branch_without_supersession(tmp_path) -> None:
    """不同条件的相反判定不失效旧卡, 新卡也不接取代边, 并存为分支."""
    mem = CodingMemory(tmp_path / "branch.db")
    mem.add("r1", "u", "s", _first_patch_turn("single"))
    old = str(_cards(mem)[0]["id"])
    mem.add("r2", "u", "s", _refute_and_fix("cross"))
    cards = _cards(mem)
    assert len(cards) == 2
    assert all(str(row["outcome"]) != SUPERSEDED_OUTCOME for row in cards)
    assert mem.store.lineage_targets("u", (old,), REL_SUPERSEDED_BY) == {}
    mem.close()


def test_same_condition_conflict_supersedes(tmp_path) -> None:
    """同条件的失败判定失效旧卡, 新卡从同条件前驱接取代边."""
    mem = CodingMemory(tmp_path / "branch.db")
    mem.add("r1", "u", "s", _first_patch_turn("single"))
    old = str(_cards(mem)[0]["id"])
    mem.add("r2", "u", "s", _refute_and_fix("single"))
    cards = _cards(mem)
    assert len(cards) == 2
    old_row = next(row for row in cards if str(row["id"]) == old)
    assert old_row["outcome"] == SUPERSEDED_OUTCOME
    successors = mem.store.lineage_targets("u", (old,), REL_SUPERSEDED_BY)
    assert len(successors.get(old, ())) == 1
    mem.close()


def test_unconditional_keeps_legacy_supersession(tmp_path) -> None:
    """无条件判定维持既有互斥语义, 行为不回归."""
    mem = CodingMemory(tmp_path / "branch.db")
    mem.add("r1", "u", "s", _first_patch_turn(None))
    old = str(_cards(mem)[0]["id"])
    mem.add("r2", "u", "s", _refute_and_fix(None))
    cards = _cards(mem)
    assert len(cards) == 2
    old_row = next(row for row in cards if str(row["id"]) == old)
    assert old_row["outcome"] == SUPERSEDED_OUTCOME
    mem.close()


def test_active_branches_lists_open_versions_per_condition(tmp_path) -> None:
    """active_branches 按条件键列出同一补丁的有效卡."""
    mem = CodingMemory(tmp_path / "branch.db")
    mem.add("r1", "u", "s", _first_patch_turn("single"))
    card_id = str(_cards(mem)[0]["id"])
    row = mem.store.db.execute(
        "SELECT patch_key FROM episode_versions WHERE user_id='u' AND card=?", (card_id,)
    ).fetchone()
    branches = active_branches(mem.store.db, "u", str(row["patch_key"]))
    assert branches == {"tenant=single": card_id}
    assert active_branches(mem.store.db, "u", "no-such-key") == {}
    mem.close()


def _patch_key(mem: CodingMemory, card_id: str) -> str:
    """返回某张卡登记的补丁键."""
    row = mem.store.db.execute(
        "SELECT patch_key FROM episode_versions WHERE user_id='u' AND card=?", (card_id,)
    ).fetchone()
    return str(row["patch_key"])


def _branches(mem: CodingMemory, card_id: str) -> dict[str, str]:
    """与给定卡同一补丁下各条件的有效卡."""
    return active_branches(mem.store.db, "u", _patch_key(mem, card_id))


def _outcome(mem: CodingMemory, card_id: str) -> str:
    """返回某张卡的当前结局."""
    row = next(item for item in _cards(mem) if str(item["id"]) == card_id)
    return str(row["outcome"])


def _observed(module: str, ok: bool) -> str:
    """接口 load_cache 在指定模块下的观测行, 模块即条件."""
    return f"metric=load actual={1 if ok else 0} expected=1 module={module}"


def _check(module: str, ok: bool) -> SourceMessage:
    """只含检查回执与观测行的一轮: 结论绑定到会话里待测的那一版补丁."""
    verdict = _PASSED if ok else _FAILED
    return SourceMessage("tool", f"{verdict}\n{_observed(module, ok)}")


def test_same_interface_name_branches_by_module(tmp_path) -> None:
    """同名接口不同语义: 同一补丁下的结论按模块条件并存, 冲突只降级受影响的分支.

    正对照: load_cache 在 cache 下通过、在 session 下另行通过, 两张卡并存互不取代。
    反对照: session 下随后失败, 只关闭 session 的版本, cache 的版本保持有效。
    """
    mem = CodingMemory(tmp_path / "branch.db")
    mem.add(
        "r1",
        "u",
        "s",
        [
            SourceMessage("user", "tests/test_cache.py 的 test_load 失败，需要修复缓存。"),
            SourceMessage("assistant", f"修复：\n{_PATCH}\n{_PASSED}\n{_observed('cache', True)}"),
        ],
    )
    cache_card = str(_cards(mem)[0]["id"])
    mem.add("r2", "u", "s", [_check("session", True)])
    session_card = _branches(mem, cache_card)["module=session"]
    assert _branches(mem, cache_card) == {
        "module=cache": cache_card,
        "module=session": session_card,
    }
    assert mem.store.lineage_targets("u", (cache_card,), REL_SUPERSEDED_BY) == {}
    # 反对照: 同一接口在 session 下失败
    mem.add("r3", "u", "s", [_check("session", False)])
    assert _branches(mem, cache_card) == {"module=cache": cache_card}
    assert _outcome(mem, session_card) == SUPERSEDED_OUTCOME
    assert _outcome(mem, cache_card) != SUPERSEDED_OUTCOME
    mem.close()


def test_retry_after_revocation_reopens_only_that_branch(tmp_path) -> None:
    """撤销后重试: 一个条件下的修法被撤销, 重试通过后只重开该分支.

    正对照: 撤销 → 重试通过, 新卡从同条件的已撤销前驱接取代边, 另一条件不受影响。
    反对照: 之后另一条件被撤销, 只关闭那一个分支, 重开的分支保持有效。
    """
    mem = CodingMemory(tmp_path / "branch.db")
    mem.add("r1", "u", "s", _first_patch_turn("single"))
    single_card = str(_cards(mem)[0]["id"])
    mem.add("r2", "u", "s", [SourceMessage("tool", f"{_PASSED}\n{_spoken('cross', '正确')}")])
    cross_card = _branches(mem, single_card)["tenant=cross"]
    # 撤销: 单租户下失败
    mem.add("r3", "u", "s", [SourceMessage("tool", f"{_FAILED}\n{_spoken('single', '错误')}")])
    assert _branches(mem, single_card) == {"tenant=cross": cross_card}
    # 重试通过: 修复换了写法, 是新的一版补丁
    mem.add(
        "r4",
        "u",
        "s",
        [
            SourceMessage(
                "assistant", f"修复：\n{_RETRY}\n{_PASSED}\n{_spoken('single', '正确')}"
            )
        ],
    )
    retried = next(
        str(row["id"]) for row in _cards(mem) if str(row["request_id"]) == "r4"
    )
    successors = mem.store.lineage_targets("u", (single_card,), REL_SUPERSEDED_BY)
    assert successors.get(single_card, ()) == (retried,)
    assert _branches(mem, retried) == {"tenant=single": retried}
    assert _outcome(mem, cross_card) != SUPERSEDED_OUTCOME
    # 反对照: 跨租户下失败, 只关闭跨租户分支, 重开的单租户分支保持有效
    mem.add("r5", "u", "s", [SourceMessage("tool", f"{_FAILED}\n{_spoken('cross', '错误')}")])
    assert _outcome(mem, retried) != SUPERSEDED_OUTCOME
    assert _branches(mem, retried) == {"tenant=single": retried}
    mem.close()
