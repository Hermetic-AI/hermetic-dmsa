"""P6 六组配对结果，离线查看字段提议、编译状态和覆盖路径。"""

from __future__ import annotations

from html import escape
from statistics import mean

from benchmarks.p6.control import read
from benchmarks.p6.domain_inputs import ROOT
from benchmarks.p6.domain_replay import BASE, NEW
from benchmarks.p6.refine import DEST
from benchmarks.p6.report import HEAD, TAIL, rate
from benchmarks.p6.run import cases
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

NAMES = {
    "P2": "规则",
    "P3": "语义",
    "P3.2": "表达式编译",
    "P3.3": "关系验证",
    "P3.4": "自适应编译",
    "P3.5": "多层覆盖",
}
OPS = {
    "set": "赋值",
    "restore": "恢复",
    "add": "追加",
    "remove": "撤回",
    "deny": "否认",
    "proposal": "提案",
    "unknown": "未定",
    "replace": "替换",
    "override": "局部覆盖",
}


def detail(c: Json, r: Json) -> str:
    """所有原文与短答转义后展示。"""
    tags = [c["domain"]]
    a, b = r["P3.3"], r["P3.5"]
    trace = b["trace"]
    layers = trace.get("layers", {})
    if layers.get("edges"):
        tags.append("edge")
    if layers.get("conflicts"):
        tags.append("conflict")
    for k in ("correct", "exact"):
        if a[k] != b[k]:
            tags.append(k + ("up" if b[k] else "down"))
    if r["P3.4"]["keep"] != b["keep"]:
        tags.append("layer")
    html = f"""<details class="{" ".join(tags)}"><summary>
    <small>{c["id"]} · {c["domain"]}</small>　{escape(c["query"])}
    P3.5 {"<b>答对</b>" if b["correct"] else "<em>未命中</em>"}</summary><ol>"""
    events = {e["origin"]: e for e in r["events"].get("events", [])}
    for pos, text in c["texts"].items():
        e = events.get(pos, {})
        item = trace.get("fields", {}).get(str(pos))
        line = "未参与新编译"
        if item:
            line = f"{item['slot']} · {item['kind']} · {OPS[e['op']]} · {item['value']}"
            for t in item["terms"]:
                state = {True: "满足", False: "不满足", None: "未知"}[t["match"]]
                line += f" / {t['key']} {t['op']} {t['operands']} → {state}"
        html += f"<li>{escape(text)}<br><small>{escape(line)}</small></li>"
    html += f"</ol><p>参考证据 {c['keep']}　参考短答 {escape(c['gold'])}</p>"
    for pos in trace.get("unverified_actions", []):
        html += f"<p>原件 {pos} 无明确操作依据，跳过该提议。</p>"
    for e in layers.get("edges", []):
        html += f"<p>层级 {e['depth']} · 原件 {e['old']} → {e['new']} · {OPS[e['action']]}</p>"
    for x in layers.get("conflicts", []):
        html += "<p>保留分支 · " + escape(x["slot"] + " / " + x["reason"]) + "</p>"
    html += "<section><table><tr><th>版本</th><th>保留原件</th><th>回答</th><th>证据全对</th></tr>"
    for g in NAMES:
        item = r[g]
        html += f"""<tr><td>{g}</td><td>{item["keep"]}</td><td>{escape(item["prediction"])}</td>
        <td>{"是" if item["exact"] else "否"}</td></tr>"""
    return html + "</table></section></details>"


def build() -> None:
    """确认旧记录逐题一致后生成报告。"""
    rows = read(ROOT / "checked" / "paired.jsonl")
    source = read(DEST / "paired.jsonl")
    data = cases()
    if len({r["domain_version"] for r in rows}) != 1:
        raise ConsoleError("混合版本")
    for c, s, r in zip(data, source, rows, strict=True):
        if r["id"] != c["id"] or any(r[k] != s[k] for k in (*BASE, "sha", "model", "audit", "id")):
            raise ConsoleError("旧记录有变化")
    title = "领域自适应条件编译与多层覆盖"
    html = HEAD.replace("P2 与 P3", title).replace("语义条件与修订意图", title)
    calls = sum(not x[g]["reused"] for x in rows for g in NEW)
    cost = mean(x["extract_seconds"] for x in rows)
    html += f"""<aside>前四组使用冻结成绩。本次复测参考了第 55 题的集合语义及第 49 题的操作依据。
    P3.4 在 P3.3 基础上增加一次模型提取，
    平均 {cost:.2f} 秒/题。P3.5 共享这次提取。
    相同原件按题复用历史短答，新增答题 {calls} 次。</aside>
    <section><table><tr><th>版本</th><th>短答正确</th><th>证据全对</th>
    <th>漏掉必要证据 ↓</th><th>含多余原件 ↓</th></tr>"""
    for g, title in NAMES.items():
        html += (
            f"<tr><td>{g} · {title}</td>"
            + "".join(
                "<td>" + rate(rows, g, k) + "</td>" for k in ("correct", "exact", "lost", "noise")
            )
            + "</tr>"
        )
    html += """</table></section><p>短答忽略空白、列表顺序及大小写。
    证据全对要求保留集合与标注完全相同。
    固定候选的开发集回放，不代表全库检索或独立留出集效果。
    筛选进退步时以 P3.3 为基准，与 P3.5 对照。</p>
    <p>本批只有一条跨层覆盖边，深层嵌套由独立单元测试覆盖。首轮 P3.5 答对 42 题，
    加入操作原文核验后恢复第 49 题。参看第 47 题的相对时间和第 55 题的名单撤回。</p>
    <h2>逐题检查</h2>"""
    kinds = {
        "correctup": "短答改善",
        "correctdown": "短答退步",
        "exactup": "证据改善",
        "exactdown": "证据退步",
        "layer": "多层图改变交付",
        "edge": "有图关系",
        "conflict": "关系冲突",
    }
    for name, options in [
        ("全部领域", {x["domain"]: x["domain"] for x in data}),
        ("全部结果", kinds),
    ]:
        html += f'<select aria-label="{name}"><option value="">{name}</option>'
        html += (
            "".join(f'<option value="{k}">{v}</option>' for k, v in options.items()) + "</select> "
        )
    html += '<span id="count"></span>'
    html += "".join(detail(c, r) for c, r in zip(data, rows, strict=True))
    (ROOT / "checked" / "compare.html").write_text(html + TAIL, encoding="utf8")


if __name__ == "__main__":
    build()
