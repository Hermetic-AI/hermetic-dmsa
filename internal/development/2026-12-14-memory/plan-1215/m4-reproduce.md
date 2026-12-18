# M4 已见题与热检索复跑

2026-12-15。在 hermetic-dmsa 子仓内使用 PowerShell，先执行以下环境设置。两个实验独立，计时时请单独运行。只用仓库自带已见题、合成正文和临时 SQLite。未提交文件及换行符会影响摘要。若候选产品或冻结输入已变化，先标记版本差异，再单独记录新的实验。

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYTHONHASHSEED = '0'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:DMSA_RSI_MODELS = 'false'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
$py = '.venv/Scripts/python.exe'
```

## 1. 复跑最终工作树的 24 组

[三轮摘要](m4-comparison.json)的数组依次对应开工时、第一次合入、修复后。三个阶段都用了同一个 snapshot 函数。每个阶段的各组分开执行，使用当次全关结果比较。复跑按最后一列逐题检查，核对相同的失败题号、记录重算和完整性。脚本会在临时目录保留输出，末行显示路径。早期版本有未提交文件，单独检出 HEAD 无法重建。

```powershell
@'
from pathlib import Path
import hashlib
import json
import os
import runpy
import subprocess
import sys
import tempfile

root = Path(tempfile.mkdtemp(prefix="m4-verify-"))
runpy.run_path("tests/test_memory_api_eval06_matrix.py")["snapshot"](root)
ref = json.loads(Path("internal/development/2026-12-14-memory/plan-1215/m4-comparison.json").read_bytes())
manifest = json.loads((root / "snapshot.json").read_bytes())
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
assert all(digest(root / name) == h for name, h in manifest.items())
payload = "".join(f"{manifest[p]}  {p}\n" for p in sorted(manifest) if p.startswith("src/"))
assert hashlib.sha256(payload.encode()).hexdigest() == ref["product_python_sha256"][-1]
folder = Path("benchmarks/memory_api/eval06_delivery")
assert digest(folder / "freeze.json") == ref["frozen_manifest_sha256"]
frozen = json.loads((folder / "freeze.json").read_bytes())["sha256"]
assert len(frozen) == 58 and all(digest(Path(k)) == v for k, v in frozen.items())
assert len(ref["runs"]) == 24
for r in ref["runs"]:
    suite, arm = r["suite"], r["arm"]
    assert suite in ("v2", "confirmation", "confirmation-extra")
    out = f"{suite}-{arm}"
    args = [sys.executable, "-B", "-m", "benchmarks.memory_api.replay",
            "--arm", arm, "--repeat", "1", "--out-dir", out]
    if suite == "v2":
        args += ["--cases", str(folder / "v2/dev_cases.jsonl"),
                 "--gold", str(folder / "v2/dev_gold.jsonl")]
    else:
        args += ["--suite", suite]
    if arm != "baseline":
        args += ["--compare", f"{suite}-baseline/results.json"]
    env = {**os.environ, "PYTHONPATH": str(root / "src"), "PYTHONHASHSEED": "0"}
    subprocess.run(args, cwd=root, env=env, check=True, stdout=subprocess.DEVNULL)
    result = json.loads((root / out / "results.json").read_bytes())
    assert result["status"] == "completed" and result["official_score"] is None
    assert result["recompute_from_records_identical"]
    assert arm == "baseline" or result["comparison"]["comparable"]
    assert not any(c["integrity"] for c in result["cases"])
    assert len(result["cases"]) == r["total"]
    assert [c["case_id"] for c in result["cases"] if not c["passed"]] == r["final_failures"]
    sys.stdout.write(out + " OK\n")
sys.stdout.write(str(root))
'@ | & $py -B -
if ($LASTEXITCODE) { throw 'Replay failed' }
```

## 2. 同库轮换的热检索

只考察一条能稳定命中的中文截止日期，其他文本是干扰项。6 组轮流先跑，每组每种规模预热 12 次、记录 108 次。每次核对完整正文，避免把漏答误作加速。只计 SDK Search 调用，P95 用从小到大第 103 个耗时。未模拟网络、并发、重复写入或大规模索引维护。延迟不作可重复断言。

```powershell
@'
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import statistics
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

baseline = SearchPolicy(dense_weight=0, neighbor_window=0, scope_revision=0,
                        support_state=0, recheck=0, evidence_sets=0, source_span=0)
core = replace(baseline, scope_revision=1, support_state=1)
arms = {
    "baseline": baseline,
    "core_01_05": core,
    "core_02": replace(core, recheck=1),
    "core_03": replace(core, evidence_sets=1),
    "core_04": replace(core, source_span=1),
    "full": replace(core, recheck=1, evidence_sets=1, source_span=1),
}
answer = "红松票据报销截止日期为四月十七日。"
query = "红松票据报销截止日期"
report = {}
with TemporaryDirectory() as tmp:
    memory = CodingMemory(Path(tmp) / "measure.db", policy=baseline)
    try:
        memory.add("one", "u", "s", [SourceMessage("user", answer)])
        for batch in range(5):
            rows = [
                SourceMessage("user", sha256(str(i).encode()).hexdigest() + " 归档备忘。")
                for i in range(100 * batch, 100 * (batch + 1))
            ]
            memory.add(f"r{batch}", "u", "s", rows)
            if batch not in (0, 4):
                continue
            count = memory.store.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            assert count == (batch + 1) * 100 + 1
            samples = {key: [] for key in arms}
            names = list(arms)
            for turn in range(120):
                offset = turn % len(names)
                for name in names[offset:] + names[:offset]:
                    policy = arms[name]
                    start = perf_counter_ns()
                    hits = memory.search(query, "u", 1, policy=policy)
                    elapsed = (perf_counter_ns() - start) / 1e6
                    assert len(hits) == 1 and hits[0].content.splitlines()[-1] == answer
                    if turn >= 12:
                        samples[name].append(elapsed)
            report[count] = {
                key: {"n": len(ms), "median_ms": round(statistics.median(ms), 3),
                      "p95_ms": round(sorted(ms)[math.ceil(len(ms) * .95) - 1], 3)}
                for key, ms in samples.items()
            }
    finally:
        memory.close()
import sys
sys.stdout.write(json.dumps(report, indent=2))
'@ | & $py -B -
if ($LASTEXITCODE) { throw 'Warm search failed' }
```

[返回联合验收](m4-coordination.md)
