"""控制台前端工程检查与冒烟检查的 pytest 包装。

两个脚本都零依赖、零构建，只依赖 PATH 上的 node；node 不在 PATH 时整体跳过。
子进程一律 ``shell=False``，与控制台白名单子进程的做法保持一致。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"
FRONTEND_CHECK = TOOLS_DIR / "frontend_check.mjs"
FRONTEND_SMOKE = TOOLS_DIR / "frontend_smoke.mjs"
TOOL_TIMEOUT_SECONDS = 45
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node 不在 PATH 上，跳过前端工程检查")


def run_tool(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """以 shell=False 运行一个前端检查脚本并返回完整结果。"""
    assert NODE is not None
    return subprocess.run(
        [NODE, str(script), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=TOOL_TIMEOUT_SECONDS,
        shell=False,
        check=False,
    )


def assert_clean(result: subprocess.CompletedProcess[str], script: Path) -> None:
    """断言脚本以 0 退出，并把完整输出带进失败信息。"""
    header = (
        f"--- {script.name} stdout ---\n{result.stdout}\n"
        f"--- {script.name} stderr ---\n{result.stderr}"
    )
    assert result.returncode == 0, f"{script.name} 退出码 {result.returncode}\n{header}"


def test_frontend_check_reports_no_problem() -> None:
    """全部模块的相对 import 可解析、具名导出齐全且语法正确。"""
    assert_clean(run_tool(FRONTEND_CHECK), FRONTEND_CHECK)


def test_frontend_smoke_renders_every_view() -> None:
    """每个视图的 render 都不抛异常、返回元素，且根元素至少有一个子节点。"""
    assert_clean(run_tool(FRONTEND_SMOKE), FRONTEND_SMOKE)


def test_frontend_check_detects_missing_module_and_export(tmp_path: Path) -> None:
    """缺失模块与不存在的具名导出都会被判为问题，而不是静默通过。"""
    (tmp_path / "good.js").write_text("export const a = 1;\n", encoding="utf-8")
    broken = 'import { a, missing } from "./good.js";\nimport { b } from "./nope.js";\n'
    (tmp_path / "bad.js").write_text(f"{broken}export const c = a + b;\n", encoding="utf-8")

    result = run_tool(FRONTEND_CHECK, f"--root={tmp_path}", "--no-syntax")

    assert result.returncode != 0
    assert "nope.js" in result.stdout
    assert "missing" in result.stdout


def test_frontend_smoke_detects_blank_root(tmp_path: Path) -> None:
    """面板构建了却没有 append 回根元素时必须报错：浏览器里表现为整页空白。"""
    views = tmp_path / "views"
    views.mkdir()
    (views / "blank.js").write_text(
        "export async function render(ctx) {\n"
        "  const root = document.createElement('div');\n"
        "  const panel = document.createElement('section');\n"
        "  panel.textContent = 'built but never appended';\n"
        "  return root;\n"
        "}\n",
        encoding="utf-8",
    )

    result = run_tool(FRONTEND_SMOKE, f"--root={tmp_path}")

    assert result.returncode != 0
    assert "没有任何子节点" in result.stdout


def test_eval_launch_output_run_id_matches_backend_out() -> None:
    """矩阵任务的 out 是 benchmarks/results/<run_id>.json，前端能反解出 run_id。

    批次完成提示要靠它拼对比页链接；这里直接对真实模块做 ESM 导入断言，避免
    提示链接指向空 id。
    """
    script = (
        "import { pathToFileURL } from 'node:url';"
        "const mod = await import(pathToFileURL("
        f"{str(REPO_ROOT / 'src/dmsa/console/static/js/views/eval-launch-batch.js')!r}"
        " ).href);"
        "const outputRunId = mod.outputRunId;"
        "const ok = outputRunId({params:{out:'benchmarks/results/console-coding-proxy-2.json'}})"
        " === 'console-coding-proxy-2';"
        "const bad = outputRunId({params:{}}) === '';"
        "if (!ok || !bad) { console.error('outputRunId mismatch'); process.exit(1); }"
    )
    assert NODE is not None
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        cwd=REPO_ROOT,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=TOOL_TIMEOUT_SECONDS,
        shell=False,
        check=False,
    )
    assert result.returncode == 0, result.stderr
