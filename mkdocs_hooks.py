"""从当前源码生成参考表，并为 Markdown 和 HTML 建立本地搜索索引。"""

from __future__ import annotations

import ast
import json
import re
from functools import partial
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, cast

from markdown.extensions.toc import slugify
from mkdocs.utils import meta

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src" / "dmsa"


def _unicode_slugify(value: str, separator: str) -> str:
    """保留中日韩字符，使站内锚点与仓库链接一致。"""
    return cast(str, slugify(value, separator, unicode=True))


def _tree(path: str) -> ast.Module:
    """只解析源码，构建过程不连接数据库或模型。"""
    return ast.parse((SRC / path).read_text(encoding="utf-8"))


def _reference() -> str:
    """从 FastAPI 装饰器、请求类及策略声明构建表格。"""
    rows = ["| 请求 | 启用条件 | 处理函数 |", "| --- | --- | --- |"]
    for module, condition in [("app", "基础服务"), ("feedback", "注入 RSI")]:
        for node in ast.walk(_tree(f"mcp_server/http/{module}.py")):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for call in node.decorator_list:
                if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                    continue
                if call.func.attr not in {"post", "get", "put", "patch", "delete"}:
                    continue
                route = ast.literal_eval(call.args[0])
                method = call.func.attr.upper()
                rows.append(f"| `{method} {route}` | {condition} | `{module}.{node.name}` |")

    for path, names in [
        ("mcp_server/http/contracts.py", {"AddContract", "SearchContract", "MessageContract"}),
        ("memory/coding/models.py", {"SearchPolicy"}),
    ]:
        for cls in _tree(path).body:
            if not isinstance(cls, ast.ClassDef) or cls.name not in names:
                continue
            rows.extend(["", f"## {cls.name}", "", "| 字段 | 类型 | 声明 |", "| --- | --- | --- |"])
            for field in cls.body:
                if not isinstance(field, ast.AnnAssign):
                    continue
                kind = ast.unparse(field.annotation).replace("|", "∣")
                default = ast.unparse(field.value) if field.value else "必填"
                rows.append(f"| `{ast.unparse(field.target)}` | `{kind}` | `{default}` |")
    return "\n".join(rows)


def on_config(config: Any, **kwargs: Any) -> Any:
    """版本、目录和锚点都以项目配置为准。"""
    config["mdx_configs"]["toc"]["slugify"] = _unicode_slugify
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    config.extra["release"] = re.findall(r'(?m)^version = "([^"]+)"', project)[0]
    return config


def on_page_markdown(markdown: str, page: Any, config: Any, **kwargs: Any) -> str:
    """生成正文并区分历史材料与使用说明。"""
    path = page.file.src_uri
    if path == "api/reference.md":
        markdown = markdown.replace("<!-- reference -->", _reference())
    if path == "blog/index.md":
        groups = {
            "datasets": "数据集与评测",
            "architecture": "系统全景",
            "innovations": "六项创新",
            "experiments": "实验与复验",
            "frontier": "研究设想",
            "foundation": "基础案例",
        }
        posts = []
        for folder, heading in groups.items():
            items = []
            for file in config["_pages_for_search"]:
                if not file.src_uri.startswith(f"blog/{folder}/") or file.name == "index":
                    continue
                body, info = meta.get_data(file.content_string)
                title = body.strip().splitlines()[0].lstrip("# ")
                link = file.src_uri.removeprefix("blog/")
                entry = f"[{title}]({link})"
                if folder == "datasets":
                    entry = f"    - {entry}"
                else:
                    entry = f"### {entry}\n\n{info['summary']}　·　{info['published']}"
                items.append((str(info["published"]), title, entry))
            if items:
                items.sort(key=lambda row: row[1])
                if folder == "datasets":
                    posts.extend(
                        [
                            f"## {heading}",
                            f"[专栏导读与分阶段目录](datasets/index.md) · 共 {len(items)} 篇",
                            '??? note "按编号浏览全部文章"',
                            "\n".join(row[2] for row in items),
                        ]
                    )
                    continue
                items.sort(key=lambda row: row[0], reverse=True)
                posts.extend([f"## {heading}", *(row[2] for row in items)])
        markdown = markdown.replace("<!-- posts -->", "\n\n".join(posts))

    def source(match: re.Match[str]) -> str:
        label, link = match.groups()
        name, _, anchor = link.partition("#")
        target = (ROOT / "docs" / Path(path).parent / name).resolve()
        if target.is_relative_to(ROOT / "internal") or target.is_relative_to(ROOT / "docs/note"):
            return label
        if target.is_relative_to(ROOT / "docs"):
            return match[0]
        if not target.is_relative_to(ROOT):
            return label
        if not target.exists():
            return label + "（原始材料未随库提供）"
        url = (
            f"{config.repo_url}/blob/main/{target.relative_to(ROOT).as_posix()}"
            if config.use_directory_urls
            else target.as_uri()
        )
        return f"[{label}]({url}" + (f"#{anchor}" if anchor else "") + ")"

    return re.sub(r"\[([^\]\n]+)\]\(((?:\.\./|note/)[^)\n]+)\)", source, markdown)


def _source_prefix(page: Path, config: Any) -> str:
    """本地构建在项目内时使用相对链接，外部构建不暴露工作区绝对路径。"""
    if not config.use_directory_urls and page.is_relative_to(ROOT):
        return "../" * len(page.parent.relative_to(ROOT).parts)
    return f"{config.repo_url}/blob/main/"


def on_post_page(output: str, page: Any, config: Any, **kwargs: Any) -> str:
    """等站内链接解析完毕，再转换离线页的源码和用例链接。"""
    if config.use_directory_urls:
        return output
    dest = (Path(config.site_dir) / page.file.dest_uri).resolve()
    return output.replace(f'href="{ROOT.as_uri()}/', f'href="{_source_prefix(dest, config)}')


class _Text(HTMLParser):
    """忽略脚本和样式，只为可读正文生成索引。"""

    def __init__(self) -> None:
        super().__init__()
        self.hidden = False
        self.words: list[str] = []
        self.sections: list[tuple[str, list[str]]] = [("", self.words)]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """记录章节锚点。"""
        if tag in {"script", "style", "svg"}:
            self.hidden = True
        anchor = dict(attrs).get("id")
        if tag in {"h2", "h3", "section"} and anchor:
            self.words = []
            self.sections.append((anchor, self.words))

    def handle_endtag(self, tag: str) -> None:
        """恢复正文采集。"""
        if tag in {"script", "style", "svg"}:
            self.hidden = False

    def handle_data(self, data: str) -> None:
        """收录正文。"""
        if not self.hidden:
            self.words.append(data)


def _index(title: str, url: str, html: str, group: str) -> list[list[str]]:
    """让每个搜索结果能跳到对应段落。"""
    parser = _Text()
    parser.feed(html)
    result = []
    for anchor, words in parser.sections:
        plain = " ".join(" ".join(words).split()).replace("¶", "")
        if plain:
            result.append([title, url + ("#" + anchor if anchor else ""), plain, group])
    return result


def on_post_build(config: Any, **kwargs: Any) -> None:
    """索引交付内容，给独立 HTML 加回站链接，避免发布工作区内部文件。"""
    root = Path(config.site_dir)
    entries = []
    for file in config["_pages_for_search"]:
        page = file.page
        group = page.parent.title if page.parent else "Docs"
        if file.src_uri.startswith("memory/"):
            group = "Agent Memory 技术与研究"
        elif file.src_uri.startswith("blog/datasets/"):
            group = "数据集与评测"
        elif file.src_uri.startswith("blog/"):
            group = "技术博客"
        entries.extend(_index(page.title, file.dest_uri, page.content, group))

    for path in (root / "manual").rglob("*.html"):
        if not (ROOT / "docs" / path.relative_to(root)).is_file():
            continue
        html = path.read_text(encoding="utf-8")
        title = re.findall(r"<title>(.*?)</title>", html)[0]
        url = path.relative_to(root).as_posix()
        entries.extend(_index(title, url, html, "控制台"))
        if "data-docs-back" in html:
            continue
        prefix = "../" * url.count("/")
        section = "manual/library"
        back = section + ("/" if config.use_directory_urls else ".html")
        button = (
            f'<a data-docs-back href="{prefix}{back}" style="position:fixed;'
            "bottom:16px;right:16px;z-index:9999;border-radius:8px;background:#152f4c;"
            'padding:9px 14px;color:white;font:14px sans-serif">← 返回目录</a>'
        )
        html = html.replace("</body>", button + "</body>")
        html = re.sub(r'href="([^"]+)"', partial(_link, page=path, root=root, config=config), html)
        path.write_text(html, encoding="utf-8")
    payload = json.dumps(entries, ensure_ascii=False, separators=(",", ":"))
    (root / "assets" / "index.js").write_text("window.docsIndex=" + payload, encoding="utf-8")


def _link(match: re.Match[str], page: Path, root: Path, config: Any) -> str:
    """保留图文内部跳转，把未发布的源码链接指回仓库。"""
    href = match[1]
    if href.startswith(("#", "https:", "http:", "mailto:")):
        return match[0]
    target = (page.parent / href.split("#")[0]).resolve()
    if target.is_relative_to(root) and target.exists():
        return match[0]
    original = (ROOT / "docs" / page.relative_to(root).parent / href.split("#")[0]).resolve()
    if original.is_relative_to(ROOT / "docs"):
        for file in config["_pages_for_search"]:
            if file.abs_src_path and original == Path(file.abs_src_path):
                prefix = "../" * (len(page.relative_to(root).parts) - 1)
                return f'href="{prefix}{file.dest_uri}"'
    if original.is_relative_to(SRC) and original.is_file():
        prefix = _source_prefix(page.resolve(), config)
        return f'href="{prefix}{original.relative_to(ROOT).as_posix()}"'
    return 'title="原研究记录所引用的文件未随站点提供"'


def on_nav(nav: Any, config: Any, files: Any, **kwargs: Any) -> Any:
    """分开管理可检索的文档与主导航。"""
    config["_pages_for_search"] = [file for file in files if file.page is not None]
    return nav
