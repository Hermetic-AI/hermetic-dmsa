"""公开文档的核对记录与迁移跳转。仅在明确确认单篇文章后更新指纹。"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import posixpath
import re
from datetime import date
from pathlib import Path
from typing import Any

from mkdocs.exceptions import PluginError
from mkdocs.utils import meta

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
INDEX = ROOT / "docs-evidence.json"
PLAN = ROOT / "internal/development/2026-12-14-memory/plan-1215"
LOG = logging.getLogger("mkdocs.docs")
REDIRECTS = {
    "quickstart.md": "guides/quickstart.md",
    "connect.md": "guides/connect.md",
    "deployment.md": "guides/deployment.md",
    "security-and-data.md": "guides/security-and-data.md",
    "principles.md": "architecture/principles.md",
    "integrated-rsi.md": "architecture/integrated-rsi.md",
    "reference.md": "api/reference.md",
    "api-reference.md": "api/api-reference.md",
    "evaluation-runbook.md": "evaluation/evaluation-runbook.md",
    "method-card.md": "evaluation/method-card.md",
    "paper-mapping.md": "evaluation/paper-mapping.md",
    "library.md": "manual/library.md",
    "research.md": "algorithms/research.md",
    "algorithms/task-state.md": "algorithms/1214-scope.md#task-state",
    "blog/revision.md": "blog/foundation/revision.md",
    "blog/evidence.md": "blog/foundation/evidence.md",
    "blog/black-box.md": "blog/experiments/black-box.md",
    "architecture.md": "architecture/principles.md",
    "coding-memory-guide.md": "guides/connect.md",
    "design/coding-memory.md": "architecture/principles.md",
    "integrations.md": "guides/connect.md",
    "USAGE.md": "guides/quickstart.md",
    "archive.md": "blog/index.md",
    "maintain.md": "blog/index.md",
    "release-checklist.md": "guides/deployment.md",
    "OPEN_ISSUES.md": "evaluation/progress.md",
    "note/1214创新方向/index.html": "algorithms/research.md",
    "note/1214创新方向/model-study/index.html": "evaluation/progress.md",
    "note/1214创新方向/prompts/index.html": "blog/index.md",
}


def _fingerprint(path: Path, data: dict[str, Any]) -> str:
    """以代码、测试和文章所引用的评测摘要为核对依据。"""
    body, info = meta.get_data(path.read_text("utf8"))
    title = body.strip().splitlines()[0]
    if not re.fullmatch(r"# (?:\d+ [^｜]+｜[^｜]+|[^：]+：[^：]+)", title) or re.search(
        r"[?？!！]|^# (?:\d+ )?(为什么|如何|怎么|当.*时|最应该|震惊|揭秘|必看)", title
    ):
        raise PluginError(f"博客标题不符合规范 {path} {title}")
    if not info.get("summary") or not info.get("sources") or not isinstance(info["sources"], list):
        raise PluginError(f"请补齐摘要及来源列表 {path}")
    for key in ["published", "verified"]:
        try:
            date.fromisoformat(str(info.get(key)))
        except ValueError as exc:
            raise PluginError(f"{path} 缺少日期 {key}") from exc
    digest = hashlib.sha256()
    for source in sorted(info["sources"]):
        digest.update(source.encode())
        if source == "m5":
            digest.update(json.dumps(data["m5"], sort_keys=True).encode())
            continue
        file = (ROOT / source).resolve()
        if not file.is_relative_to(ROOT) or not file.is_file():
            raise PluginError(f"{path} 引用的依据缺失 {source}")
        digest.update(file.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def _check_report(data: dict[str, Any]) -> None:
    """有原始记录时核查发布摘录，缺少内部目录时仍可独立建站。"""
    results = PLAN / "m5/results.json"
    if not results.exists():
        return
    original = json.loads(results.read_text("utf8"))
    snapshots = json.loads((PLAN / "m4-comparison.json").read_text("utf8"))
    if not (
        original["sources"][-1] == snapshots["snapshot_sha256"][-1] == data["snapshot"]
        and snapshots["product_python_sha256"][-1] == data["python"]
    ):
        raise PluginError("M5 来源快照不一致，请复核研究进展")
    for key, row in data["groups"].items():
        arm = original["arms"][key]
        metrics = arm["measures"]
        if row[1:] != [
            arm["passed"],
            arm["total"],
            *metrics["required_complete_rate"][:2],
            *metrics["allowed_empty_rate"][:2],
        ]:
            raise PluginError(f"M5 公开摘要与原记录不符 {key}")


def _check_repair(data: dict[str, Any], folder: str) -> None:
    """只有同一批独立题的原版、修复版可以并排展示。"""
    results = PLAN.parent / folder / "acceptance"
    if folder in {"repair-1216e", "repair-1216f2"}:
        results /= "formal"
    results /= "results.json"
    if not results.exists():
        return
    run = json.loads(results.read_bytes())
    if (
        not run["all_recomputed"]
        or run["smoke"]
        or run["official_score"] is not None
        or run["sources"] != data["sources"]
        or run["inputs"] != data["inputs"]
        or hashlib.sha256(results.read_bytes()).hexdigest() != data["results"]
    ):
        raise PluginError("独立复验来源有变")
    if len(data["groups"]) != 6:
        raise PluginError("独立复验缺少配置")
    for name, row in data["groups"].items():
        before = run["arms"]["old_" + name]
        after = run["arms"]["new_" + name]
        if (
            before["total"] != after["total"]
            or row[1:]
            != [
                before["passed"],
                after["passed"],
                after["total"],
                before["required_empty"][0],
                *after["required_empty"],
            ]
            or before["required_empty"][1] != after["required_empty"][1]
        ):
            raise PluginError(f"独立复验公开摘要与原记录不符 {name}")


def _review(confirm: str | None = None) -> set[str]:
    """只接受逐篇确认，禁止构建时自动覆盖核对记录。"""
    data = json.loads(INDEX.read_text("utf8"))
    _check_report(data["m5"])
    _check_repair(data["repair"], "repair-1216")
    _check_repair(data["followup"], "repair-1216b")
    _check_repair(data["final"], "repair-1216c")
    _check_repair(data["batch_e"], "repair-1216e")
    _check_repair(data["batch_f"], "repair-1216f2")
    pending = set()
    found = False
    for path in (DOCS / "blog").rglob("*.md"):
        if path.name in {"index.md", "AGENTS.md"}:
            continue
        uri = path.relative_to(DOCS).as_posix()
        if path.parent.name not in {
            "foundation",
            "datasets",
            "architecture",
            "innovations",
            "experiments",
            "frontier",
        }:
            raise PluginError(f"未分配博客栏目 {uri}")
        stamp = _fingerprint(path, data)
        if confirm == uri:
            found = True
            data["reviewed"][uri] = stamp
        if stamp != data["reviewed"].get(uri):
            pending.add(uri)
    if confirm:
        if not found:
            raise PluginError(f"未找到文章 {confirm}")
        INDEX.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf8", newline="\n"
        )
    return pending


def on_pre_build(config: Any, **kwargs: Any) -> None:
    """每次构建都核对，严格构建阻止过期资料发布。"""
    config["_review"] = _review()
    for uri in sorted(config["_review"]):
        LOG.warning("来源有变化，请重新核对 %s", uri)


def on_serve(server: Any, config: Any, builder: Any, **kwargs: Any) -> Any:
    """本机额外监听测试和原始汇总，内部文件不复制到站点。"""
    for path in (
        ROOT / "tests",
        PLAN / "m5/results.json",
        PLAN / "m4-comparison.json",
        PLAN.parent / "repair-1216/acceptance/results.json",
        PLAN.parent / "repair-1216b/acceptance/results.json",
        PLAN.parent / "repair-1216c/acceptance/results.json",
        PLAN.parent / "repair-1216e/acceptance/formal/results.json",
        PLAN.parent / "repair-1216f2/acceptance/formal/results.json",
    ):
        if path.exists():
            server.watch(str(path), builder)
    return server


def on_page_markdown(markdown: str, page: Any, config: Any, **kwargs: Any) -> str:
    """显示核对日期和阅读状态。"""
    if page.file.src_uri.startswith("blog/") and "verified" in page.meta:
        state = "依据有变，待复核" if page.file.src_uri in config["_review"] else "已核对"
        heading, _, rest = markdown.strip().partition("\n")
        return f"{heading}\n\n*{page.meta['verified']} · {state}*\n{rest}"
    return markdown


def on_post_build(config: Any, **kwargs: Any) -> None:
    """兼容迁移前的站内书签，旧研发页只指向公开介绍。"""
    root = Path(config.site_dir)

    def output(name: str) -> str:
        if name.endswith(".html") or name.endswith("/index.md") or not config.use_directory_urls:
            return name.removesuffix(".md") + ".html" if name.endswith(".md") else name
        return name.removesuffix(".md") + "/index.html"

    for old, new in REDIRECTS.items():
        path = root / output(old)
        target, _, anchor = new.partition("#")
        dest = output(target)
        if not (root / dest).is_file():
            raise PluginError(f"缺失迁移目标 {dest}")
        path.parent.mkdir(parents=True, exist_ok=True)
        link = posixpath.relpath(dest, posixpath.dirname(output(old)))
        fragment = f'"#{anchor}"' if anchor else "location.hash"
        href = f"{link}#{anchor}" if anchor else link
        path.write_text(
            f'<!doctype html><html lang="zh"><meta charset="utf-8"><title>文档已迁移</title>'
            f'<a href="{href}">前往新页面</a>'
            f'<script>location.replace("{link}"+location.search+{fragment})</script></html>',
            "utf8",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--review", required=True, help="已人工核对的路径，如 blog/innovations/01-scope.md"
    )
    _review(parser.parse_args().review)
