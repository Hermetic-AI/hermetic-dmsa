"""调用签名只能生成可核对、唯一的实验候选。"""

from benchmarks.coding.keyword_candidate import keyword_candidates


def test_unique_imported_signature_produces_candidate():
    files = {
        "src/pkg/caller.py": (
            "from .callee import work\ndef task(flag):\n    return work(_p_use_flag=flag)\n"
        ),
        "src/pkg/callee.py": "def work(_p_flag=False, **kwargs):\n    return _p_flag\n",
    }
    rows = keyword_candidates(files, "src/pkg/caller.py", "task")
    assert [(x["old"], x["new"]) for x in rows] == [("_p_use_flag", "_p_flag")]


def test_no_candidate_for_valid_or_ambiguous_or_unresolved_call():
    files = {"src/pkg/caller.py": "def task():\n    return work(_p_use_flag=True)\n"}
    assert keyword_candidates(files, "src/pkg/caller.py", "task") == []


def test_rejects_locally_shadowed_import():
    files = {
        "src/pkg/caller.py": (
            "from .callee import work\ndef task(work):\n    return work(_p_use_flag=True)\n"
        ),
        "src/pkg/callee.py": "def work(_p_flag=False, **kwargs): pass\n",
    }
    assert keyword_candidates(files, "src/pkg/caller.py", "task") == []
    files["src/pkg/caller.py"] = (
        "from .callee import work\ndef task():\n    return work(_p_flag=True)\n"
    )
    files["src/pkg/callee.py"] = "def work(_p_flag=False): pass\n"
    assert keyword_candidates(files, "src/pkg/caller.py", "task") == []
    files["src/pkg/caller.py"] = (
        "from .callee import work\ndef task():\n    return work(_p_use_flag=True)\n"
    )
    files["src/pkg/callee.py"] = "def work(_p_flag=False, _p_use=False): pass\n"
    assert keyword_candidates(files, "src/pkg/caller.py", "task") == []
