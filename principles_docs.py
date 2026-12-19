"""维护技术原理的单页阅读规范，独立生成首页和开发参考中的开关对照。"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

from mkdocs.exceptions import PluginError

SRC = Path(__file__).resolve().parent / "src/dmsa"


def _defaults() -> dict[str, int]:
    """读取实际策略默认值，不依赖运行中的服务配置。"""
    models = SRC / "memory/coding/models.py"
    tree = ast.parse(models.read_text(encoding="utf-8"))
    policy = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "SearchPolicy")
    return {
        n.target.id: ast.literal_eval(n.value)
        for n in policy.body
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.value is not None
    }


FEATURES = [
    ("scope", "条件化局部更新", "只在规定适用的范围里更新旧值", "scope_revision"),
    ("recheck", "库内证据复查", "顺着修订线索找回缺失的原文", "recheck"),
    ("sets", "完整证据组合", "在有限的篇幅里凑齐必要前提", "evidence_sets"),
    ("span", "原始证据定位", "摘录时保住日期、对象和例外", "source_span"),
    ("state", "失效传播与历史一致性", "重新核实建议，保留过去的理由", "support_state"),
    ("eval", "反事实评测", "只改一个条件，检查判断是否随之改变", ""),
]


def _features(*, reference: bool = False) -> str:
    """首页与开发参考共用方向清单。实验设置只出现在参考页。"""
    defaults = _defaults()
    label = "实验环境变量" if reference else "解决的问题"
    rows = [f"| 方向 | {label} | 源码默认值 |", "| --- | --- | --- |"]
    for number, (slug, name, explanation, field) in enumerate(FEATURES, 1):
        title = f"{number:02} {name}"
        if reference:
            what = f"`DMSA_FEATURE_{field.upper()}`" if field else "无"
        else:
            title = f"[{title}](algorithms/1214-{slug}.md)"
            what = explanation
        status = "独立评测"
        if field:
            status = "关闭" if defaults[field] == 0 else f"档位 {defaults[field]}"
        rows.append(f"| {title} | {what} | {status} |")
    return "\n".join(rows)


def _lesson(page: Any) -> bool:
    """从实际导航识别整组原理文章，包括将来新增的文章。"""
    return any(section.title == "技术原理" for section in page.ancestors)


def _check_lesson(markdown: str, name: str) -> None:
    """拦截不适合原理讲解的标题、工程指令、字符画和过长代码。"""
    if not re.match(
        r"^# \d+(?:\.\d+)? [^\n?？!！：｜]+\n+\*\*[A-Za-z][^\n*]+\*\*\n+\*\*",
        markdown.strip(),
    ):
        raise PluginError(f"{name} 需要编号技术标题、加粗英文副标题和直白判断")
    forbidden = (
        r"[┌┐└┘├┤─│▶]|(?:--+>|==+>)|(?:src/dmsa|tests/|internal/|docs/)|"
        r"DMSA_FEATURE_|SearchPolicy|pytest|pip install|\.py\b|\.md\b|"
        r"综上所述|值得注意的是|不可否认|赋能|抓手|闭环|颠覆性|一文看懂"
    )
    if re.search(forbidden, markdown):
        raise PluginError(f"{name} 请去掉开发指令、字符画或空泛表达")
    for snippet in re.findall(r"(?:```|~~~)python\n(.*?)(?:```|~~~)", markdown, re.S):
        if len(snippet.strip().splitlines()) > 15:
            raise PluginError(f"{name} 教学原型请控制在 15 行内")


def on_page_content(html: str, page: Any, **kwargs: Any) -> str:
    """原理页只保留站点目录的本页定位，正文自包含。"""
    if not _lesson(page):
        return html
    html = re.sub(r'<a [^>]*class="headerlink"[^>]*>.*?</a>', "", html)
    html = re.sub(r'<a id="__codelineno-[^"]+"[^>]*></a>', "", html)
    if re.search(r"<(?:a|img|script|iframe|object|embed|link)\b|(?:href|src)\s*=", html, re.I):
        raise PluginError(f"{page.file.src_uri} 原理页不能跳转或引用外部资源")
    if html.count("<figure") < 2 or not all(k in html for k in ("Add", "Search", "教学")):
        raise PluginError(f"{page.file.src_uri} 缺少原理图、读写图或教学原型")
    return html


def on_page_markdown(markdown: str, page: Any, **kwargs: Any) -> str:
    """直接检查原理页，将配置说明限制在原理页之外。"""
    path = page.file.src_uri
    if _lesson(page):
        page.edit_url = None
        _check_lesson(markdown, path)
    if path == "index.md":
        return markdown.replace("<!-- current-features -->", _features())
    if path == "api/reference.md":
        return markdown.replace("<!-- experiment-switches -->", _features(reference=True))
    return markdown
