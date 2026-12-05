"""在真实祖先提交运行公开 API，单独检验有跨文件栈证据时的两种读法。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from benchmarks.coding.chain_trials import _budget, _case, _http, _read
from benchmarks.coding.public_cases import checkout, git
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import codec
from benchmarks.coding.public_solver import solve, version
from benchmarks.coding.source_read_trials import read_window, write
from dmsa.errors import DMSAError

PROBE = """
import json,sys
from pathlib import Path
root=Path.cwd()
sys.path.insert(0,str(root/'src'))
import humanize
pairs=[]
def observe(frame,event,arg):
    if event!='call' or not frame.f_back:
        return
    a,b=frame.f_back,frame
    if a.f_code.co_name!=sys.argv[1]:
        return
    points=[]
    for f in (a,b):
        path=Path(f.f_code.co_filename)
        if not path.is_absolute() or not path.is_relative_to(root/'src'/'humanize'):
            return
        points.append((path.relative_to(root).as_posix(),f.f_lineno,f.f_code.co_name))
    if points[0][0]!=points[1][0] and points not in pairs:
        pairs.append(points)
sys.setprofile(observe)
getattr(humanize,sys.argv[1])(123456789)
sys.setprofile(None)
sys.stdout.write(json.dumps(pairs))
"""


def witness(repo: Path, root: Path, case: dict, symbol: str):
    """调用祖先版本的公开函数，记录实际出现的相邻帧。"""
    ancestor = git(repo, "rev-parse", case["revision"] + "^").decode().strip()
    checkout(repo, ancestor, root)
    output = subprocess.check_output(
        [sys.executable, "-c", PROBE, symbol],
        cwd=root,
        env={**os.environ, "PYTHONUTF8": "1"},
        encoding="utf8",
        timeout=30,
    )
    frames = json.loads(output)
    if not frames:
        raise DMSAError("historical API call had no cross-file frames")
    return ancestor, "\n".join(
        "[observed call stack]\n"
        + "\n".join(f'  File "{path}", line {line}, in {name}' for path, line, name in pair)
        for pair in frames
    )


def run(lab: Path, dest: Path):
    """同一祖先栈、同一题目和预算，仅改变返回位置与对应补读。"""
    repo = lab / "sources" / "humanize"
    model, tok = version(), codec()
    rows = []
    for ref, symbol in (("ca892b3", "intword"), ("984526c", "intcomma")):
        case = _case(repo, "bug", ref, lab, "holdout")
        with tempfile.TemporaryDirectory() as tmp:
            ancestor, trace = witness(repo, Path(tmp) / "ancestor", case, symbol)
        turns = [
            {
                "request_id": ancestor,
                "session_id": ancestor,
                "messages": [{"role": "tool", "content": trace}],
            }
        ]
        for mode in (1, 2):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "checkout"
                checkout(repo, case["revision"], root)
                raw, _, _ = _http(turns, case, mode, Path(tmp))
                # 单入口臂的正文不能把第二个栈帧重新泄露给解题器。
                evidence = _budget(tok, raw.partition("[request=")[0])
                first, second = _read(
                    root, "humanize", case["query"], evidence, mode, tok, exact=True
                )
                if first is None or (mode == 2 and second is None):
                    raise DMSAError("controlled read did not deliver the requested locations")
                result = solve(
                    root,
                    case["query"],
                    "humanize",
                    evidence,
                    model,
                    lab / "cache",
                    extra=first,
                    second=second,
                    read_window=lambda s: read_window(tok, s),
                    repair=True,
                )
                code, log = judge(repo, case, root, result["edit_status"])
                if code not in (0, 1):
                    raise DMSAError("invalid judge: " + log)
                rows.append(
                    {
                        **result,
                        "repo": "humanize",
                        "task": case["task"],
                        "model": model,
                        "mode": mode,
                        "test_exit": code,
                        "source_tokens": 256,
                        "history_tokens": len(tok.encode(evidence).ids),
                        "reads": [
                            {"path": v.path, "first": v.first, "symbol": v.symbol}
                            for v in (first, second)
                            if v
                        ],
                        "history_revision": ancestor,
                        "history_trace": trace,
                        "returned_chain": raw.partition("[request=")[0],
                    }
                )
    write(dest, {"cohort": "supplementary observed ancestor calls", "rows": rows})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("lab", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    run(a.lab.resolve(), a.output.resolve())
