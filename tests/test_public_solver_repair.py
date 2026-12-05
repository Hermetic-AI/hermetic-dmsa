"""所有组共享输出上限，错误修正只使用已展示源码。"""

import io
import json

import pytest

from benchmarks.coding import generation_cache, public_solver
from benchmarks.coding.evidence_packaging import augment_sources, prune_evidence
from dmsa.memory import CodingMemoryValidationError, SourceRead


def test_one_retry_budget_and_atomic_edits(tmp_path, monkeypatch):
    folder = tmp_path / "src"
    folder.mkdir()
    file = folder / "a.py"
    file.write_text("VALUE = 1\n", encoding="utf8")
    calls = []

    def generate(prompt, model, cache, limit):
        calls.append((prompt, limit))
        assert file.read_text("utf8") == "VALUE = 1\n"
        body = "VALUE = (" if len(calls) == 1 else "VALUE = 2"
        return str(len(calls)), {
            "response": json.dumps(
                {"edits": [{"file": "src/a.py", "first": 1, "last": 1, "replacement": body}]}
            ),
            "eval_count": 120,
            "prompt_eval_count": 50,
        }

    monkeypatch.setattr(public_solver, "_generate", generate)
    result = public_solver.solve(
        tmp_path,
        "value",
        "p",
        "",
        "digest",
        tmp_path,
        repair=True,
        extra=SourceRead("src/a.py", 1, ("VALUE = 1",), "query", ""),
        read_window=str,
    )
    assert [limit for _, limit in calls] == [256, 392]
    assert result["initial_status"] == "invalid_edit"
    assert result["edit_status"] == "edited"
    assert result["output_tokens"] == 240
    assert "Python syntax" in calls[1][0]
    assert file.read_text("utf8") == "VALUE = 2\n"


def test_retry_outside_surface_never_applies(tmp_path, monkeypatch):
    calls = []

    def generate(prompt, model, cache, limit):
        calls.append(limit)
        response = (
            "{"
            if len(calls) == 1
            else '{"edits":[{"file":"missing","first":1,"last":2,"replacement":"x"}]}'
        )
        return "key", {"response": response, "eval_count": 256, "prompt_eval_count": 10}

    monkeypatch.setattr(public_solver, "_generate", generate)
    result = public_solver.solve(tmp_path, "change", "p", "", "digest", tmp_path, repair=True)
    assert calls == [256, 256]
    assert result["edit_status"] == "invalid_edit"
    assert not (tmp_path / "missing").exists()


def test_compile_rejects_break_outside_loop_before_writing(tmp_path):
    target = tmp_path / "module.py"
    target.write_text("value = 1\n", encoding="utf8")
    reply = json.dumps(
        {"edits": [{"file": "module.py", "first": 1, "last": 1, "replacement": "break"}]}
    )
    status, reason = public_solver._apply(tmp_path, {"module.py": "1|value = 1"}, reply)
    assert status == "invalid_edit"
    assert "outside loop" in reason
    assert target.read_text("utf8") == "value = 1\n"


def test_augment_sources_adds_only_the_hunk_lines():
    """正常路径：补窗只追加证据 hunk 覆盖的当前行。"""
    files = {"src/a.py": "\n".join(f"line{n}" for n in range(1, 11))}
    sources = {"src/a.py": "1|line1\n"}
    evidence = "```diff path=src/a.py\n@@ -5,2 +5,2 @@\n-line5\n+new5\n"
    out = augment_sources(sources, evidence, files)
    assert "5|line5" in out["src/a.py"]
    assert "6|line6" in out["src/a.py"]
    assert "2|line2" not in out["src/a.py"]


def test_prune_evidence_keeps_only_actionable_diff_blocks():
    """正常路径：hunk 全部落在展示窗口外的 diff 块整块剔除，其余文本保留。"""
    sources = {"src/a.py": "5|line5\n6|line6\n"}
    evidence = (
        "症状: x\n"
        "```diff path=src/a.py\n@@ -5,2 +5,2 @@\n-line5\n+new5\n```\n"
        "```diff path=src/b.py\n@@ -9,1 +9,1 @@\n-line9\n+new9\n```\n"
        "验证: tests/test_a.py::test_x PASSED\n"
    )
    out = prune_evidence(evidence, sources)
    assert "path=src/a.py" in out
    assert "path=src/b.py" not in out
    assert "症状: x" in out
    assert "验证: tests/test_a.py::test_x PASSED" in out


def test_prune_evidence_without_diff_blocks_is_unchanged():
    """边界：证据里没有 diff 块时逐行保留。"""
    evidence = "症状: x\n验证: tests/test_a.py::test_x PASSED"
    assert prune_evidence(evidence, {}) == evidence


def test_prune_evidence_keeps_the_trailing_newline_when_nothing_is_dropped():
    """回归：没有可剔的块时必须逐字返回，末尾换行不能被吃掉。"""
    evidence = "[episode] \n"
    assert prune_evidence(evidence, {"src/a.py": "1|x\n"}) == evidence


def test_prune_evidence_keeps_the_trailing_newline_when_a_block_is_dropped():
    """回归：真的剔掉块时也要保留原证据的末尾换行。"""
    sources = {"src/a.py": "5|line5\n"}
    evidence = "症状: x\n```diff path=src/b.py\n@@ -9,1 +9,1 @@\n-line9\n+new9\n```\n"
    out = prune_evidence(evidence, sources)
    assert "path=src/b.py" not in out
    assert out == "症状: x\n"


def test_unknown_evidence_mode_is_rejected(tmp_path):
    """异常路径：未知的证据装包方式必须报错。"""
    with pytest.raises(CodingMemoryValidationError):
        public_solver.solve(
            tmp_path, "x", "p", "", "digest", tmp_path, repair=True, evidence_mode="bogus"
        )


def test_augment_makes_a_module_level_hunk_line_editable(tmp_path, monkeypatch):
    """正常路径：模块级常量不在 AST 窗口内，补窗后模型照证据改这一行才能落地。"""
    folder = tmp_path / "src"
    folder.mkdir()
    (folder / "a.py").write_text("VALUE = 1\n\n\ndef alpha(x):\n    return x\n", encoding="utf8")
    evidence = "```diff path=src/a.py\n@@ -1,1 +1,1 @@\n-VALUE = 1\n+VALUE = 2\n"
    reply = json.dumps(
        {"edits": [{"file": "src/a.py", "first": 1, "last": 1, "replacement": "VALUE = 2"}]}
    )

    def generate(prompt, model, cache, limit):
        return "key", {"response": reply, "eval_count": 100, "prompt_eval_count": 10}

    monkeypatch.setattr(public_solver, "_generate", generate)
    kept = public_solver.solve(
        tmp_path, "alpha", "p", evidence, "digest", tmp_path, repair=True
    )
    assert kept["edit_status"] == "invalid_edit"
    assert "outside shown lines" in kept["initial_error"]
    augmented = public_solver.solve(
        tmp_path, "alpha", "p", evidence, "digest", tmp_path, repair=True, evidence_mode="augment"
    )
    assert augmented["edit_status"] == "edited"
    assert (folder / "a.py").read_text("utf8").startswith("VALUE = 2")


def test_generation_without_usage_statistics_is_retried(tmp_path, monkeypatch):
    """异常路径：被抢占的响应缺少 usage 统计时必须重发。"""
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(timeout)
        payload = {"response": "x"}
        if len(calls) > 1:
            payload |= {"prompt_eval_count": 5, "eval_count": 2}
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    key, output = public_solver._generate("prompt", "model", tmp_path, 8)
    assert len(calls) == 2
    assert output["prompt_eval_count"] == 5
    assert (tmp_path / (key + ".json")).exists()


def test_cached_response_without_statistics_is_regenerated(tmp_path, monkeypatch):
    """边界：缓存里留下缺少统计的载荷时必须丢弃并重发。"""
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(1)
        return io.BytesIO(
            json.dumps({"response": "x", "prompt_eval_count": 5, "eval_count": 2}).encode()
        )

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    key, _ = public_solver._generate("prompt", "model", tmp_path, 8)
    (tmp_path / (key + ".json")).write_text(json.dumps({"response": "x"}), encoding="utf8")
    _, output = public_solver._generate("prompt", "model", tmp_path, 8)
    assert len(calls) == 2
    assert output["prompt_eval_count"] == 5
