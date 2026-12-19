"""P6 编译与关系验证回放的离线报告。"""

from __future__ import annotations

import json
from html import escape

from benchmarks.p6.control import read
from benchmarks.p6.refine import DEST, MODES
from benchmarks.p6.report import HEAD, LABEL, TAIL, rate
from benchmarks.p6.run import SHA, cases
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

GROUPS = ("P2", "P3", *MODES)


def detail(row: Json, case: Json) -> str:
    """展开原件、模型意图、程序判断及各组保留来源。"""
    first, last = row["P3"], row["P3.3"]
    tags = [case["domain"]]
    for key in ("exact", "correct"):
        if first[key] != last[key]:
            tags.append(key + ("up" if last[key] else "down"))
    if row["P3.2"]["keep"] != first["keep"]:
        tags.append("program")
    if row["P3.2"]["keep"] != last["keep"]:
        tags.append("verification")
    html = f"""<details class="{" ".join(tags)}"><summary>
    <small>{row["id"]}　{case["domain"]}</small>
    {escape(case["query"])}　"""
    for g in GROUPS:
        html += g + (" <b>✓</b>　" if row[g]["correct"] else " <em>×</em>　")
    html += (
        "</summary><ol>"
        + "".join(f"<li>{escape(t)}</li>" for t in case["texts"].values())
        + "</ol>"
    )
    intent = LABEL.get(row["audit"].get("intent", ""), "未通过校验")
    html += f"""<p>期望证据 {case["keep"]} · 参考答案 {escape(case["gold"])} · P3 意图 {intent}</p>
    <section><table><tr><th>版本</th><th>保留原件</th><th>回答</th><th>证据全对</th></tr>"""
    for g in GROUPS:
        item = row[g]
        html += f"""<tr><td>{g}</td><td>{item["keep"]}</td><td>{escape(item["prediction"])}</td>
        <td>{"是" if item["exact"] else "否"}</td></tr>"""
    html += "</table></section>"
    trace = last["trace"]
    for c in trace["program"]["clauses"]:
        status = {True: "满足", False: "不满足", None: "未知"}[c["match"]]
        html += (
            f"<p>原件 {c['origin']} · {status} · "
            + escape(json.dumps(c["terms"], ensure_ascii=False))
            + "</p>"
        )
    graph = trace.get("graph", {})
    for edge in graph.get("edges", []):
        html += f"<p>来源 {edge['old']} → {edge['new']} · {LABEL[edge['action']]}</p>"
    reasons = {
        "no_successor": "末条没有后继",
        "ambiguous": "有多个可能的旧值",
        "scope": "范围冲突",
        "no_restore": "缺少恢复依据",
    }
    for x in graph.get("rejected", []):
        html += "<p>拒绝关系 · " + escape(reasons.get(x["reason"], x["reason"])) + "</p>"
    return html + "</details>"


def build() -> None:
    """检查基线与新记录配对后生成离线页。"""
    rows = read(DEST / "paired.jsonl")
    data = cases()
    if (
        [x["id"] for x in rows] != [c["id"] for c in data]
        or {r["sha"] for r in rows} != {SHA}
        or len({r["version"] for r in rows}) != 1
    ):
        raise ConsoleError("数据集或运行版本不匹配")
    title = "条件表达式编译与修订关系验证"
    html = HEAD.replace("P2 与 P3", title).replace("语义条件与修订意图", title)
    html += """<aside>P3.2 在原始 P3 判断上编译条件。P3.3 在 P3.2 上验证修订关系。
    各组共用题面、模型和短答规则；相同证据按题复用已有回答。漏证据和多余原件可同时出现。</aside>
    <section><table><tr><th>版本</th><th>短答正确</th><th>证据全对</th>
    <th>漏证据 ↓</th><th>多余原件 ↓</th></tr>"""
    for g in GROUPS:
        html += (
            "<tr><td>"
            + g
            + "</td>"
            + "".join(
                "<td>" + rate(rows, g, k) + "</td>" for k in ("correct", "exact", "lost", "noise")
            )
            + "</tr>"
        )
    html += """</table></section><p>对比 P3 与 P3.3。短答做格式归一后严格判分，
    可查看第 42、52 题中单位和重复值对结果的影响。
    该开发集已用于分析早期错误，结果不能代表未见题表现。原始候选固定，不含全库召回。</p>
    <h2>逐题核对</h2>"""
    filters = {
        "correctup": "短答进步",
        "correctdown": "短答退步",
        "exactup": "证据进步",
        "exactdown": "证据退步",
        "program": "编译改变证据",
        "verification": "验证改变证据",
    }
    for name, items in [
        ("全部领域", {c["domain"]: c["domain"] for c in data}),
        ("全部结果", filters),
    ]:
        html += f'<select aria-label="{name}"><option value="">{name}</option>'
        html += (
            "".join(f'<option value="{k}">{v}</option>' for k, v in items.items()) + "</select> "
        )
    html += '<span id="count"></span>'
    html += "".join(detail(r, c) for r, c in zip(rows, data, strict=True))
    (DEST / "compare.html").write_text(html + TAIL, "utf8")


if __name__ == "__main__":
    build()
