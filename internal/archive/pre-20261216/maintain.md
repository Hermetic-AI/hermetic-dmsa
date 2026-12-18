# 维护本站

正文统一在 `hermetic-dmsa/docs/` 修改。站点栏目由根目录 `mkdocs.yml` 的 `nav` 控制。默认搜索只收录当前导航中的正式文档和控制台手册。博客按成文日期倒序展示。不要编辑构建产物。

## 增加内容

1. 指南直接改对应的 Markdown。算法说明在 `docs/algorithms/`，图文入口在 `docs/library.md`。
2. 写博客时，在 `docs/blog/` 新建 Markdown，参照现有文章的 `published`、`summary` 和一级标题，博客列表会自动读取文章，无需在主导航再加一份。
3. 原始研究过程保留在 `docs/note/`，默认不发布。增加独立 HTML 时，在 `exclude_docs` 放行页面和必要资源，并从对应的手册或历史资料页链接它。不要把日志、原始数据或整个工作区加入发布目录。
4. 接口、检索策略或版本变化后重新构建。[接口参考](reference.md)直接读取代码声明。行为、使用示例和实验结论仍需人工核对。

## 本机查看

在项目目录、已安装文档依赖的环境下执行。首次安装可先安装项目随附的 PMD 包，再用 `python -m pip install -e ".[docs]"`。

- `python -m mkdocs serve` 启动本地预览。修改 Markdown 后自动刷新。
- `python -m mkdocs build --strict` 生成网站版，保留目录式链接，与现有 Pages 流程一致。
- `python -m mkdocs build --strict --no-directory-urls -d site-local` 生成可双击的本地版。Windows 下也可以双击根目录 `docs-local.cmd` 重建并打开。仅离线版会接入上级工作区的独立综述和精选研究记录，可从历史资料页进入。`workspace_docs.py` 负责读取原件。

## 维护位置

首页正文统一在 `docs/index.md`。`current_docs.py` 读取 `docs/research.md` 的方向表、源码默认值和联合评测报告，在首页生成摘要并核对源码指纹。导航和收录范围看 `mkdocs.yml`。模板位于 `overrides/`，样式和搜索交互在 `docs/assets/`。构建钩子 `mkdocs_hooks.py` 根据源码生成表格与全文索引，搜索在本机执行。编辑链接指向远程主分支，本地尚未提交的文件可能暂时无法在远程打开。
