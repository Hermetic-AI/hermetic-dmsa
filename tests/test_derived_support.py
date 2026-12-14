"""派生条目来源支持检查的测试（方案 §2.1 「跨仓规则」通道排查）.

合并与迁移只在写入时剔除失效来源; 这里锁定写入**之后**来源才失效的情形:
来源全部淘汰或判为争议的派生规则不再进入检索（含迁到别的仓库的那一份）,
仍有可用来源时照常检索, 非派生条目与无关淘汰不受影响。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.derived_support import unsupported_derived
from dmsa.memory.coding.ids import scope_key

POLICY = SearchPolicy(neighbor_window=0)
RULE_HEAD = "根因: 缓存失效没有递增 revision。修复: 提交后递增 revision。"
RULE_A = RULE_HEAD + "改动在 src/cache.py 的 flush_buffer。"
RULE_B = RULE_HEAD + "改动在 src/buffer.py 的 flush_buffer。"
# 目标仓库自己的证据, 用来证明检查只针对派生条目。
LOCAL = "发布前要更新变更日志里的版本号，别漏了日期。"
UNRELATED = "无关的日志格式约定，统一成一行输出。"
QUERY = "缓存 revision 修复"


def _chunk_of(memory: CodingMemory, text: str, repo: str) -> str:
    """按正文定位切片稳定 ID."""
    for row in memory.store.rows(scope_key("u", repo)):
        if str(row["text"]) == text:
            return str(row["id"])
    raise AssertionError(f"chunk not found: {text!r}")


def _served(memory: CodingMemory, chunk_id: str, repo: str, query: str = QUERY) -> bool:
    """该条目是否出现在一次检索的结果里."""
    return any(hit.id == chunk_id for hit in memory.search(query, "u", 10, repo=repo))


def _evict_all(memory: CodingMemory, repo: str) -> tuple[str, ...]:
    """淘汰作用域内全部条目（阈值高于信任度上限）, 返回被淘汰的 ID."""
    return memory.governance.forget("u", repo=repo, floor=1.1, min_age_days=0)


def _dispute(memory: CodingMemory, chunk_id: str, repo: str) -> None:
    """连续两次反驳把条目判为争议."""
    for _ in range(2):
        memory.governance.record_verdict("u", [chunk_id], repo=repo, contradicted=True)


@pytest.fixture
def memory(tmp_path: Path) -> Iterator[CodingMemory]:
    """跨仓夹具: alpha 有两份同规则证据与一条无关证据, beta 有一条本地证据."""
    mem = CodingMemory(tmp_path / "derived.sqlite", policy=POLICY)
    try:
        mem.add("r1", "u", "s1", [SourceMessage("assistant", RULE_A)], repo="alpha")
        mem.add("r2", "u", "s2", [SourceMessage("assistant", RULE_B)], repo="alpha")
        mem.add("r3", "u", "s3", [SourceMessage("assistant", UNRELATED)], repo="alpha")
        mem.add("r4", "u", "s4", [SourceMessage("assistant", LOCAL)], repo="beta")
        yield mem
    finally:
        mem.close()


def _transferred(mem: CodingMemory) -> tuple[str, tuple[str, ...]]:
    """把 alpha 的规则迁到 beta, 返回缓存规则的 (条目 ID, 来源切片 ID).

    无关证据不含仓库专有标识, 也会迁成它自己的一条规则; 这里按来源认出缓存规则。
    """
    cache_sources = {_chunk_of(mem, RULE_A, "alpha"), _chunk_of(mem, RULE_B, "alpha")}
    report = mem.transfer("u", "alpha", "beta")
    for _rule_key, chunk_id in report.transferred:
        record = next(r for r in mem.transfer_records("u", "beta") if r.chunk_id == chunk_id)
        if set(record.source_ids) == cache_sources:
            return chunk_id, record.source_ids
    raise AssertionError("cache rule was not transferred")


def test_transferred_rule_leaves_retrieval_when_all_sources_evicted(memory: CodingMemory) -> None:
    """来源在迁移之后才全部淘汰: 迁到目标仓库的规则不再被检索到."""
    rule, sources = _transferred(memory)
    assert _served(memory, rule, "beta")
    evicted = _evict_all(memory, "alpha")
    assert set(sources) <= set(evicted)
    assert not _served(memory, rule, "beta")
    # 目标仓库自己的证据不受影响
    assert _served(memory, _chunk_of(memory, LOCAL, "beta"), "beta", "变更日志 版本号")


def test_transferred_rule_stays_while_one_source_usable(memory: CodingMemory) -> None:
    """边界条件: 只淘汰一条来源, 规则正文仍被剩余来源支持, 照常检索."""
    rule, sources = _transferred(memory)
    _evict_all(memory, "alpha")
    assert not _served(memory, rule, "beta")
    memory.governance.restore("u", sources[:1], repo="alpha")
    states = memory.governance.states("u", sources, repo="alpha")
    assert sorted(states.values()) == ["evicted", "neutral"]  # 恰好一条来源仍可用
    assert _served(memory, rule, "beta")


def test_restoring_all_sources_brings_rule_back(memory: CodingMemory) -> None:
    """来源恢复后规则重新参与检索: 检查跟着来源状态走, 不是一次性的删除."""
    rule, _sources = _transferred(memory)
    evicted = _evict_all(memory, "alpha")
    assert not _served(memory, rule, "beta")
    memory.governance.restore("u", evicted, repo="alpha")
    assert _served(memory, rule, "beta")


def test_unrelated_eviction_does_not_hide_rule(memory: CodingMemory) -> None:
    """反例对照: 被淘汰的只是源仓库里无关的条目, 规则不受牵连."""
    rule, sources = _transferred(memory)
    unrelated = _chunk_of(memory, UNRELATED, "alpha")
    _evict_all(memory, "alpha")
    memory.governance.restore("u", sources, repo="alpha")  # 只留下无关的那条被淘汰
    states = memory.governance.states("u", [unrelated, *sources], repo="alpha")
    assert states[unrelated] == "evicted"
    assert [states[source] for source in sources] == ["neutral", "neutral"]
    assert _served(memory, rule, "beta")


def test_disputed_sources_hide_rule_like_evicted_ones(memory: CodingMemory) -> None:
    """来源判为争议与淘汰同等对待: 全部来源争议后规则退出检索."""
    rule, sources = _transferred(memory)
    for source in sources:
        _dispute(memory, source, "alpha")
    assert set(memory.governance.states("u", sources, repo="alpha").values()) == {"disputed"}
    assert not _served(memory, rule, "beta")


def test_consolidated_rule_follows_its_sources(memory: CodingMemory) -> None:
    """同作用域的合并条目走同一道检查."""
    written = memory.consolidate("u", "alpha", min_group=2).written[0]
    assert _served(memory, written, "alpha")
    _evict_all(memory, "alpha")
    assert not _served(memory, written, "alpha")


def test_unsupported_derived_ignores_plain_chunks_and_empty_input(memory: CodingMemory) -> None:
    """单元: 非派生条目与空输入不产生任何判定."""
    scope = scope_key("u", "alpha")
    plain = _chunk_of(memory, RULE_A, "alpha")
    assert unsupported_derived(memory.store.db, scope, ()) == set()
    assert unsupported_derived(memory.store.db, scope, [plain, "missing-id"]) == set()
