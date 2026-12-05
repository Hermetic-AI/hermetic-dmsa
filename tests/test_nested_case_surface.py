"""回放包内测试时，裁判有权读取新用例，解题器只能编辑给出的包源码。"""

import subprocess

from benchmarks.coding.public_cases import candidate
from benchmarks.coding.public_solver import package_files


def test_package_local_tests_are_judged_and_excluded_from_edit_surface(tmp_path):
    repo = tmp_path / "widgets"
    folder = repo / "widgets"
    tests = folder / "tests"
    tests.mkdir(parents=True)
    (folder / "widget.py").write_text("def count(): return 1\n", "utf8")
    old = tests / "test_old.py"
    old.write_text("def test_old(): assert True\n", "utf8")

    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=Local", "-c", "user.email=replay@localhost", *args],
            cwd=repo,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "parent")
    old.unlink()
    (tests / "test_count.py").write_text("def test_count(): assert 1 == 1\n", "utf8")
    git("add", "-A")
    git("commit", "-qm", "fix count")
    assert candidate(repo, "HEAD", "bug")["nodes"] == ["widgets/tests/test_count.py::test_count"]
    assert set(package_files(repo, "widgets")) == {"widgets/widget.py"}
