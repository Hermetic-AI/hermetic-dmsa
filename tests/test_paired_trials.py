"""验证发布门禁的退出码来自独立保留测试；解题器自述不会影响判分。"""

import subprocess
import sys

from benchmarks.coding.paired_trials import collect
from dmsa.gradient.release import evaluate


def test_independent_test_runner_with_local_checkout(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=repo,
            text=True,
        ).strip()

    git("init", "-q")
    (repo / "answer.py").write_text("def answer(): return 0\n")
    git("add", "answer.py")
    git("commit", "-qm", "fixture")
    (tmp_path / "test_answer.py").write_text(
        "from answer import answer\ndef test_answer(): assert answer()==1\n"
    )
    solver = tmp_path / "local_solver.py"
    solver.write_text(
        "import json,sys\nfrom pathlib import Path\np=json.load(sys.stdin)\n"
        "if p['evidence']:\n"
        " (Path(p['repo_path'])/'answer.py').write_text('def answer(): return 1\\n')\n"
        "sys.stdout.write('{\"resolved\":true}')"
    )
    task = {
        "repo": "fixture",
        "checkout": "repo",
        "revision": git("rev-parse", "HEAD"),
        "task": "answer",
        "kind": "bug",
        "noise": "relevant",
        "seed": 0,
        "split": "dev",
        "query": "answer regression",
        "history": [
            {
                "request_id": "r",
                "session_id": "s",
                "messages": [{"role": "user", "content": "answer regression"}],
            }
        ],
        "test_file": "test_answer.py",
    }
    report = collect(
        {
            "model": "local deterministic test double",
            "solver_argv": [sys.executable, str(solver)],
            "baseline": {},
            "policies": {"candidate": {"diagnostic_weight": 0.5}},
            "tasks": [task],
        },
        tmp_path,
    )
    assert report["rows"][0]["candidate_exit"] == 0
    assert report["controls"][0]["test_exit"] == 1
    assert evaluate(report)["status"] == "insufficient_support"
    assert (repo / "answer.py").read_text() == "def answer(): return 0\n"
