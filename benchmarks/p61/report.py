"""离线六组报告。脚本只筛选已转义的静态数据。"""

from __future__ import annotations

import json
from html import escape

from benchmarks.p61.data import GROUPS, OUT
from benchmarks.p61.results import export, load_rows, summary
from dmsa.console.comparison.store import Json

HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>P6.1 · 复杂条件与长历史</title>
<style>
body{margin:0;background:#f3f6f6;color:#142f3e;font:16px/1.65 system-ui}
main{max-width:1100px;margin:40px auto;padding:0 4%}
small{color:#386371;letter-spacing:.03em}h1,h2{line-height:1.25}
h2{margin-top:36px}b{color:#00685c}em{font-style:normal;color:#ad421f}
section{overflow:auto;background:white;border-radius:12px;margin:15px 0}
table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}
td,th{text-align:right;padding:11px 14px;border-bottom:1px solid #dee7e7}
td:first-child,th:first-child{text-align:left}
th{background:#163645;color:white}tr:hover{background:#edf7f6}
aside{padding:16px;border-left:4px solid #087065;background:#e2f1ee}
details{padding:13px 15px;background:white;margin:8px 0;border-radius:8px}
summary,select{cursor:pointer}select,input{border-radius:7px;padding:8px;font:inherit;
border:1px solid #a4b7bc;margin:3px 0;background:white;color:inherit}
mark{background:#d4f1e7;color:#124a40}summary{line-height:1.8}li{padding:3px}
@media(max-width:600px){body{font-size:14px}h1{font-size:23px}input{max-width:90%}}
</style><body><main><small>HERMETIC DMSA　/　P6.1　·　official_score: null · 本地代理指标</small>
<h1>复杂条件与长历史 · 六组对照</h1>
<p>40 段独立编写的历史，120 道题，310 条原件。每段历史提出三个不同问题。
模型为本机 Qwen3 8B。六组看到相同的全量授权原件，不做向量或词面检索。</p>"""
END = """</main><script>
const f=Array.from(document.querySelectorAll('select')),q=document.querySelector('input');
function update(){let n=0;for(const d of document.querySelectorAll('details')){
d.hidden=f.some(s=>s.value&&!d.classList.contains(s.value))||
 !d.textContent.toLowerCase().includes(q.value.trim().toLowerCase());
if(!d.hidden)n++}document.querySelector('#count').textContent=n+' / 120'}
for(const s of f)s.onchange=update;q.oninput=update;update()</script></body></html>"""
STATUS = {"ok": "已执行", "skipped": "超过上限", "invalid": "校验回退", "error": "提取异常"}


def table(headers: list[str], rows: list[list[str]]) -> str:
    """标头与单元格转义。"""
    head = "".join("<th>" + escape(v) + "</th>" for v in headers)
    body = "".join(
        "<tr>" + "".join("<td>" + escape(v) + "</td>" for v in row) + "</tr>" for row in rows
    )
    return f"<section><table><tr>{head}</tr>{body}</table></section>"


def detail(r: Json) -> str:
    """题号、标注、两次模型的检查状态和原文均可复核。"""
    tags = [r["kind"], r["story"], "d" + str(r["depth"])]
    if r["bundle"]["status"] != "ok":
        tags.append("fallback")
    if r["audit"]["status"] != "ok":
        tags.append("raw")
    if r["P3.4"]["keep"] != r["P3.5"]["keep"]:
        tags.append("layer")
    if r["P3.5"]["lost"]:
        tags.append("missing")
    if r["P3.3"]["correct"] != r["P3.5"]["correct"]:
        tags.append("win" if r["P3.5"]["correct"] else "loss")
    title = f"""<details class="{" ".join(tags)}"><summary>
    <small>{r["id"]} · {r["kind"]} · {escape(r["domain"])}</small>　{escape(r["query"])}
    P3.5 {"<b>答对</b>" if r["P3.5"]["correct"] else "<em>未命中</em>"}</summary>"""
    texts = "".join(
        "<li>" + ("<mark>" + escape(text) + "</mark>" if i in r["keep"] else escape(text)) + "</li>"
        for i, text in r["texts"].items()
    )
    title += f"""<p>参考短答 <b>{escape(r["gold"])}</b>　参考原件 {r["keep"]}（绿色标出）</p>
    <p>语义判断 {STATUS[r["audit"]["status"]]} · 字段提取 {STATUS[r["bundle"]["status"]]}</p>"""
    results = []
    for g in GROUPS:
        x = r[g]
        results.append(
            [
                g,
                x["prediction"],
                str(x["keep"]),
                "是" if x["correct"] else "否",
                "是" if x["exact"] else "否",
            ]
        )
    audit = ""
    if r["bundle"].get("events"):
        audit = table(
            ["来源", "提议字段", "操作", "值", "限制短语", "通过出处检查"],
            [
                [
                    str(e["origin"]),
                    str(e["slot"]),
                    str(e["op"]),
                    str(e["value"]),
                    " / ".join(t["rule"] for t in e["conditions"]) or "—",
                    "是" if e["valid"] else "否",
                ]
                for e in r["bundle"]["events"]
            ],
        )
    layers = r["P3.5"]["trace"].get("layers", {})
    for edge in layers.get("edges", []):
        audit += f"<p>层 {edge['depth']} · 原件 {edge['old']} → {edge['new']}"
        audit += f" · {escape(edge['action'])}</p>"
    for item in layers.get("conflicts", []):
        audit += "<p>暂不覆盖 · " + escape(item["slot"] + " / " + item["reason"]) + "</p>"
    return (
        title
        + table(["版本", "短答", "保留来源", "答对", "证据全对"], results)
        + f"<ol>{texts}</ol>{audit}</details>"
    )


def build() -> None:
    """冻结记录校验通过后再写出结果包。"""
    rows = load_rows()
    stats = summary(rows)
    export(rows, OUT)
    (OUT / "summary.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), "utf8")
    cells = []
    for g, item in stats["overall"]["groups"].items():
        values = [f"{item[k]}/120 · {item[k] / 120:.1%}" for k in ("correct", "exact")]
        cells.append([g, *values, str(item["lost"]), str(item["noise"]), f"{item['complete']}/40"])
    html = HEAD + table(
        ["版本", "短答正确", "证据全对", "漏证据 ↓", "多余证据 ↓", "三问全对"], cells
    )
    diff = stats["paired"]["P3.3→P3.5"]["correct"]
    lo, hi = diff["interval"]
    html += f"""<aside>P3.5 相对 P3.3，短答新增命中 {diff["wins"]} 题、丢失 {diff["losses"]} 题。
    差值 {diff["pp"]:+.2f} 个百分点，按 40 段历史进行一万次聚类重采样，
    95% 区间 [{lo:+.2f}, {hi:+.2f}]。区间只描述本题集的不确定性。</aside>
    <p>证据全对要求直接支持短答的来源集合与标注完全一致。漏证据与多余证据可同时出现。
    短答忽略大小写、空白及列表顺序，不忽略同义改写、额外单位或重复值。</p>"""
    html += """<h2>补充诊断 · 找全与筛选</h2>
    <p>以下指标在发现严格证据全对难以区分各组后补充。覆盖率为找回的必要来源占全部必要来源的比例，
    精确率为必要来源占交付来源的比例。先逐题计算再平均，不更改原评分。</p>"""
    html += table(
        ["版本", "平均覆盖率", "平均精确率", "平均交付条数"],
        [
            [g, f"{x['evidence_recall']:.1%}", f"{x['precision']:.1%}", f"{x['retained']:.2f}"]
            for g, x in stats["overall"]["groups"].items()
        ],
    )
    html += """<h2>重点复核</h2><p>66 题六组都保留了全部来源。多人撤回是差距最大的任务。
    搜索 H25-2 可见两队报名者被放在同一个字段，团队和成员没有分开。
    H27-2 中撤回批准与退出评审组混淆。</p>
    <p>原生字段提取在 30 道长历史题全部跳过。全批 27 题产生图关系，
    只有两条跨层覆盖边，没有进入第二层或更深的边。三至五层是题目的要求，
    不表示程序成功建出了相应深度的图。</p>"""
    for key, title in [
        ("kinds", "四类任务"),
        ("depth", "嵌套深度（不含默认层）"),
        ("length", "原件条数"),
    ]:
        html += f"<h2>{title}</h2><p>单元格为短答正确题数 / 证据全对题数。</p>"
        cells = []
        for label, info in stats[key].items():
            nums = [f"{x['correct']} / {x['exact']}" for x in info["groups"].values()]
            cells.append([label, str(info["n"]), *nums])
        html += table(["分组", "题量", *GROUPS], cells)
    html += """<h2>调用与回退</h2>
    <p>P3 最多接收 12 条，字段提取最多 6 条，超长时沿用回退路径。字段提取被跳过时沿用 P3.3。
    P2 使用同一历史的粗粒度主体和字段标注。相同问题和来源序列复用同一次短答。</p>"""
    html += table(
        ["阶段", "已执行", "超限", "校验回退", "异常"],
        [
            [name, *[str(stats[k].get(code, 0)) for code in STATUS]]
            for k, name in [("semantic", "P3 语义"), ("events", "P3.4 字段")]
        ],
    )
    html += f"""<p>实际生成 {stats["answers"]} 次短答。
    P3.4 相对 P3.3 改变 {stats["diff34"]} 题的交付，
    P3.5 在此基础上改变 {stats["diff35"]} 题。新题由同一研发助手编写并标注，未经过第三方盲审。</p>
    <h2>逐题核对</h2>"""
    filters = {
        "win": "短答改善（对 P3.3）",
        "loss": "短答退步（对 P3.3）",
        "missing": "P3.5 漏证据",
        "layer": "图改变了交付",
        "fallback": "字段未生效",
        "raw": "语义未生效",
    }
    for name, choices in [
        ("全部任务", {k: k for k in stats["kinds"]}),
        ("全部层级", {"d3": "三层", "d4": "四层", "d5": "五层"}),
        ("全部结果", filters),
    ]:
        html += f'<select aria-label="{name}"><option value="">{name}</option>'
        html += (
            "".join(f'<option value="{k}">{v}</option>' for k, v in choices.items()) + "</select> "
        )
    html += '<input aria-label="搜索" placeholder="搜索题号、原文或答案"> <span id="count"></span>'
    html += "".join(detail(row) for row in rows)
    (OUT / "compare.html").write_text(html + END, "utf8")


if __name__ == "__main__":
    build()
