"""写入噪音治理: 瞬态噪音拦截(E4)与跨语言/跨表述去重(E5)的确定性边界。"""

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.noise import cross_script_duplicate, is_transient_noise

CN_CLAIM = "Surge 代理配置：访问 N 必须分流至新加坡节点"
EN_CLAIM = "Surge proxy routes N through a Singapore node"


def test_transient_noise_captures_backlog_example():
    assert is_transient_noise("刚才 ping 了一下延迟 20ms")
    log = "$ curl http://example.com\nHTTP/1.1 200 OK\ntime=20ms\nreal 0m1.2s\ntotal 128"
    assert is_transient_noise(log)


def test_transient_noise_keeps_anchored_and_substantive_text():
    assert not is_transient_noise("缓存响应时间应在 20ms 内，见 src/cache.py 的 key() 函数")
    assert not is_transient_noise("把超时从 20ms 调到 50ms")
    assert not is_transient_noise("tests/test_cache.py::test_tenant FAILED")
    assert not is_transient_noise("```python path=cache.py\nreturn tenant\n```")
    assert not is_transient_noise("")


def test_cross_script_duplicate_uses_hard_anchor_subset():
    assert cross_script_duplicate(CN_CLAIM, EN_CLAIM)
    assert cross_script_duplicate(EN_CLAIM, CN_CLAIM)
    assert not cross_script_duplicate("return 1", "return 2")
    assert not cross_script_duplicate("Redis 缓存 N 秒过期", "Redis 集群有 N 个分片")
    assert not cross_script_duplicate("API Key 必须轮换", "API keys rotate weekly")
    assert not cross_script_duplicate(
        "Surge 代理配置：访问 N 端口 8080 必须分流", "Surge proxy routes N port 9090"
    )


def test_admission_rejects_all_noise_but_keeps_mixed_writes(tmp_path):
    mem = CodingMemory(tmp_path / "db")
    noise = mem.add_guarded("r1", "u", "s", [SourceMessage("user", "刚才 ping 了一下延迟 20ms")])
    assert noise.decision.admitted is False
    assert noise.decision.reason == "transient_noise"
    mixed = mem.add_guarded(
        "r2", "u", "s", [SourceMessage("user", "刚才 ping 了一下延迟 20ms，修好 cache.py 的 key()")]
    )
    assert mixed.decision.admitted
    assert mixed.decision.reason == "novel"
    mem.close()


def test_admission_cross_script_dedup_and_conflict(tmp_path):
    mem = CodingMemory(tmp_path / "db")
    first = mem.add_guarded("r1", "u", "s", [SourceMessage("user", CN_CLAIM)])
    assert first.decision.reason == "novel"
    second = mem.add_guarded("r2", "u", "s", [SourceMessage("user", EN_CLAIM)])
    assert second.decision.admitted is False
    assert second.decision.reason == "redundant"
    assert second.decision.duplicate_of
    rival = mem.add_guarded("r3", "u", "s", [SourceMessage("user", EN_CLAIM)], author="alice")
    assert rival.decision.admitted
    assert rival.decision.reason == "conflict_candidate"
    assert rival.decision.rival_author == ""
    mem.close()


def test_admission_keeps_distinct_numeric_facts(tmp_path):
    mem = CodingMemory(tmp_path / "db")
    mem.add_guarded(
        "r1", "u", "s", [SourceMessage("user", "Surge 代理配置：访问 N 端口 8080 必须分流")]
    )
    other = mem.add_guarded(
        "r2", "u", "s", [SourceMessage("user", "Surge proxy routes N port 9090")]
    )
    assert other.decision.reason == "novel"
    mem.close()
