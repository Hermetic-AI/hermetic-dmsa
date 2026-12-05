"""验证普通源码与实际 pytest 失败输出的来源、作用域和旧库迁移。"""

import os
import subprocess
import sys

from fastapi.testclient import TestClient

from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory
from dmsa.memory.adapters.test_contracts import _contracts, backfill_contracts

COPY = """def test_copy():
    other = original.copy()
    other.append(2)
    assert original == [1]
"""
IDENTITY = """def test_identity(a,b):
    assert a == b
    assert a is not b
"""


def fence(source):
    delim = chr(96) * 3
    return f"{delim}python path=tests/test_values.py\n{source}\n{delim}"


def test_original_source_only_and_ambiguous_control_flow():
    docs = fence(IDENTITY + "\n" + COPY)
    rows = list(_contracts(docs))
    assert [r[1] for r in rows] == ["identity", "copy.modified_copy"]
    for offset, _, _, body in rows:
        assert docs[offset:].lstrip().startswith("assert")
        for line in body.splitlines():
            start, quote = line.split(" ", 1)
            assert docs[int(start.removeprefix("chars=")) :].lstrip().startswith(quote)
    for code in (
        COPY.replace("other.append(2)", "if flag: other.append(2)"),
        COPY.replace("other.append(2)", "other.append(2)\n    other.clear()"),
        COPY.replace("assert original", "other = original\n    assert original"),
        IDENTITY.replace("a is not b", "b is not a"),
    ):
        assert not list(_contracts(fence(code)))


def test_real_pytest_failure_is_distinct_from_a_source_expectation(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_clone.py").write_text(
        "def test_copy():\n    a = [1]\n    assert len(a) == 2\n", encoding="utf8"
    )
    # 子进程 pytest 会向上寻找 ini 文件；临时目录位于本项目工作区内时会继承
    # 本项目 pyproject.toml 的 addopts（--cov 等），在禁用插件自动加载时直接报用法错误。
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf8")
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=long", "--color=no", "tests"],
        cwd=tmp_path,
        env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert run.returncode == 1
    rows = list(_contracts(run.stdout))
    assert len(rows) == 1
    _, family, node, body = rows[0]
    assert family == "copy"
    assert node == "tests/test_clone.py::test_copy"
    assert "assert len(a) == 2" in body
    assert "assert 1 == 2" in body
    assert not list(_contracts(run.stdout + "\nFAILED tests/test_extra.py::test_copy\n"))


def test_http_old_database_backfill_and_scope(tmp_path):
    policy = RetrievalPolicy().changed(history_chain=2)
    path = tmp_path / "db"
    with_memory = CodingMemory(path, policy=policy.search)
    try:
        with TestClient(
            create_app(with_memory, "k", IntegratedRSI(with_memory, frozen=policy)),
            headers={"Authorization": "Bearer k"},
        ) as http:
            scope = {"user_id": "u", "repo": "p"}
            for i, (role, body) in enumerate([("assistant", fence(COPY)), ("tool", fence(COPY))]):
                http.post(
                    "/add",
                    json={
                        **scope,
                        "request_id": str(i),
                        "session_id": "s",
                        "messages": [{"role": role, "content": body}],
                    },
                ).raise_for_status()

            def note(extra):
                r = http.post(
                    "/search",
                    json={**scope, "query": "does changing the copy change the original?", **extra},
                )
                r.raise_for_status()
                return "".join(h["content"].partition("[request=")[0] for h in r.json()["data"])

            assert "historical_expectation=tests/test_values.py::test_copy" in note({})
            assert "historical_expectation" not in note(
                {"query": "does changing the original change the copy?"}
            )
            for override in ({"known_at_revision": 1}, {"repo": "other"}, {"user_id": "v"}):
                assert "historical_expectation" not in note(override)
        db = with_memory.store.db
        with db:
            db.execute("DELETE FROM test_contracts")
            db.execute("DELETE FROM metadata WHERE key='test_contracts_v3'")
            db.execute("INSERT OR IGNORE INTO metadata VALUES('test_contracts_v1','1')")
    finally:
        with_memory.close()
    reopened = CodingMemory(path)
    try:
        backfill_contracts(reopened.store.db)
        assert reopened.store.db.execute("SELECT count(*) FROM test_contracts").fetchone()[0] == 1
    finally:
        reopened.close()
