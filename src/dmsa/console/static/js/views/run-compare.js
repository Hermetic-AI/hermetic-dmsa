import { auditPanel } from "./retrieval.js";
import { h, replace, svg } from "../dom.js";
import { panel, kv } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { openDrawer } from "../components/drawer.js";
import { chartContainer, seriesColor, scaleLinear, niceTicks, emptyChart } from "../charts/chart-core.js";
import { readDemoState, demoResults } from "./experiment-preview.js";
import {
  head,
  button,
  link,
  option,
  proxy,
  client,
  score,
  code,
  textOf,
  localStatus,
  failure,
  target,
  isPreviewMode,
  previewBanner,
} from "./experiment-contracts.js";

export const meta = { title: "对比报告", group: "评测", hidden: true };
const ms = (value) => (Number.isFinite(value) ? value.toFixed(1) + " ms" : "—");
function change(value, base, time) {
  if (!Number.isFinite(value) || !Number.isFinite(base) || (!time && base === 0)) return null;
  const delta = time ? value - base : ((value - base) * 100) / Math.abs(base);
  const better = time ? delta < 0 : delta > 0;
  return h(
    "span",
    { class: ["xp-delta", delta === 0 ? "" : better ? "xp-good" : "xp-bad"] },
    (delta > 0 ? "+" : "") + delta.toFixed(1) + (time ? " ms" : "%"),
  );
}
function summaryPanel(rows, onBaseline) {
  const body = h("div");
  const select = h(
    "select",
    { class: "select", "aria-label": "基准项目", onchange: paint },
    rows.filter((x) => !x.diagnostic).map((x) => option(x.system_id, x.name)),
  );
  function paint() {
    const base = rows.find((x) => x.system_id === select.value) || rows.find((x) => !x.diagnostic);
    onBaseline(base);
    function metric(key, label, time = false) {
      return {
        key,
        label,
        align: "right",
        render: (row) =>
          h(
            "span",
            {},
            (time ? ms : score)(row[key]),
            row === base ? null : change(row[key], base?.[key], time),
          ),
      };
    }
    replace(
      body,
      dataTable({
        rows,
        rowKey: "system_id",
        columns: [
          {
            key: "name",
            label: "记忆项目",
            render: (row) =>
              h(
                "div",
                { class: "row-tight" },
                h("span", { class: "xp-swatch", style: { background: seriesColor(rows.indexOf(row)) } }),
                h("strong", {}, row.name + (row.diagnostic ? " · 仅诊断" : "")),
                row === base ? h("span", { class: "xp-demo-tag" }, "基准") : null,
              ),
          },
          metric("f1", "F1"),
          metric("judge", "Judge"),
          metric("judge_all", "全题通过率"),
          ...Object.entries({ recall: "召回", current: "采用", answer: "答对", avoid_stale: "避免失效" }).map(
            ([key, label]) => ({
              key,
              label,
              render: (r) => score(r.dimensions?.[key]) + " / " + (r.denominators?.[key] ?? 0) + " 题",
            }),
          ),
          { key: "unsupported", label: "无依据猜中", align: "right" },
          metric("p50_ms", "检索 P50", true),
          metric("p95_ms", "检索 P95", true),
          {
            key: "tokens",
            label: "Tokens",
            align: "right",
            render: (r) => r.tokens?.toLocaleString() ?? "—",
          },
          {
            key: "completed",
            label: "完成 / 总数",
            align: "right",
            render: (r) => r.completed + " / " + r.total,
          },
          { key: "failed", label: "失败", align: "right" },
        ],
      }),
    );
  }
  paint();
  return panel({
    title: "项目表现",
    subtitle: "分数按相对变化比较，延迟按毫秒差比较。绿色表示优于基准。",
    actions: h("label", { class: "xp-controls" }, "基准项目", select),
    body,
  });
}

function plot(summary, groups, key, byCategory) {
  const rows = (byCategory ? groups : summary).filter(
    (x) => Number.isFinite(x[key]) && (byCategory ? x.category : Number.isFinite(x.p50_ms)),
  );
  if (!rows.length) return emptyChart("暂无可比较的指标");
  const legend = summary.map((r, i) => ({ label: r.name, color: seriesColor(i) }));
  const chart = chartContainer({ legend });
  const categories = [...new Set(rows.map((r) => r.category))];
  const span = Math.max(95, summary.length * 20 + 22, ...categories.map((c) => String(c).length * 13 + 10));
  const width = byCategory ? Math.max(460, span * categories.length + 72) : 460;
  const image = svg("svg", {
    viewBox: "0 0 " + width + " 214",
    role: "img",
    "aria-label": byCategory ? "分题型得分" : "得分与检索耗时",
  });
  if (width > 460) image.style.minWidth = width + "px";
  const y = scaleLinear([0, 1], [174, 16]);
  const label = (x, y, text, anchor = "middle") => svg("text", { x, y, "text-anchor": anchor }, text);
  for (const tick of [0, 0.25, 0.5, 0.75, 1]) {
    image.append(
      svg("line", { x1: 52, x2: width - 18, y1: y(tick), y2: y(tick), stroke: "var(--border)" }),
      label(43, y(tick) + 4, Math.round(100 * tick) + "%", "end"),
    );
  }
  const ticks = niceTicks(0, Math.max(1, ...rows.map((r) => r.p50_ms || 0)) * 1.1, 5);
  const x = scaleLinear([0, ticks[ticks.length - 1]], [52, width - 22]);
  const groupWidth = (width - 72) / categories.length;
  const bar = Math.min(26, (groupWidth - 16) / Math.max(summary.length, 1));
  const center = (i) => 52 + (i + 0.5) * groupWidth;
  if (byCategory) categories.forEach((c, i) => image.append(label(center(i), 198, c)));
  else for (const tick of ticks) image.append(label(x(tick), 198, tick));
  for (const row of rows) {
    const i = summary.findIndex((s) => s.system_id === row.system_id);
    if (i < 0) continue;
    const fill = legend[i].color;
    const title = svg(
      "title",
      {},
      row.name + " · " + (byCategory ? row.category : ms(row.p50_ms)) + " · " + score(row[key]),
    );
    image.append(
      byCategory
        ? svg(
            "rect",
            {
              x: center(categories.indexOf(row.category)) + (i - summary.length / 2) * bar + 1,
              y: y(row[key]),
              width: bar - 2,
              height: Math.max(1, y(0) - y(row[key])),
              rx: 3,
              fill,
            },
            title,
          )
        : svg(
            "circle",
            { cx: x(row.p50_ms), cy: y(row[key]), r: 7, fill, stroke: "var(--panel)", "stroke-width": 2 },
            title,
          ),
    );
  }
  chart.append(image);
  return chart;
}

function caseDrawer(row, names, baseline) {
  const control = row.results.find((r) => r.system_id === baseline?.system_id);
  const contrast = (r) => {
    if (
      !control ||
      control.status !== "success" ||
      r.status !== "success" ||
      control === r ||
      r.audit?.diagnostic
    )
      return null;
    const same = JSON.stringify(r.retrieved_memories) === JSON.stringify(control.retrieved_memories);
    return h("small", { class: "muted" }, same ? "与基准交付内容和顺序一致" : "与基准的交付内容或顺序有变化");
  };
  openDrawer({
    title: "样本对比 · " + row.case_id,
    subtitle: row.category,
    width: "min(1120px,96vw)",
    body: h(
      "div",
      { class: "stack" },
      kv([
        ["问题", row.query],
        ["参考答案", textOf(row.ground_truth)],
      ]),
      h(
        "div",
        { class: "xp-case-grid" },
        row.results.map((r) =>
          panel({
            title: names.get(r.system_id) || r.system_id,
            subtitle: localStatus(r.status),
            body: h(
              "div",
              { class: "stack" },
              kv([
                ["F1", score(r.scores?.f1)],
                ["Judge", score(r.scores?.judge)],
                ["检索耗时", ms(r.timing_ms?.search)],
              ]),
              h("strong", {}, "召回记忆"),
              r.retrieved_memories?.length
                ? r.retrieved_memories.map((m) => h("blockquote", { class: "xp-memory" }, textOf(m)))
                : "暂无召回",
              h("strong", {}, "最终回答"),
              code(r.prediction ?? "—"),
              contrast(r),
              auditPanel(r.audit, r),
              h("strong", {}, "评分理由"),
              h(
                "span",
                { class: "muted" },
                {
                  supported: "答案明确，有依据",
                  unsupported: "答案命中，缺少可核验的证据",
                  appropriate_abstention: "证据不足，已澄清",
                  abstention_required: "应拒答或请求澄清",
                  missing_value: "未明确采用所需值",
                  forbidden_value: "采用了禁用值",
                  ambiguous_choice: "同时推荐互斥选项",
                  uncertain: "选择不明确",
                }[r.judge_reason] ||
                  r.judge_reason ||
                  "未返回评分理由",
              ),
              r.basis === "text_proxy"
                ? h("small", { class: "muted" }, "旧题未标注来源，只能按召回文字核对。")
                : null,
              r.error_message ? h("div", { class: "alert alert-bad" }, r.error_message) : null,
            ),
          }),
        ),
      ),
    ),
  });
}

function casesPanel(summary, groups, load) {
  const names = new Map(summary.map((r) => [r.system_id, r.name]));
  const categories = [...new Set(groups.map((r) => r.category).filter(Boolean))];
  const body = h("div"),
    foot = h("div", { class: "xp-controls" });
  let generation = 0,
    baseline,
    redraw;
  function updateBaseline(row) {
    baseline = row;
    redraw?.();
  }
  const diff = h("input", { type: "checkbox", onchange: () => page(0) });
  const category = h(
    "select",
    { class: "select", "aria-label": "样本类别", onchange: () => page(0) },
    option("", "全部类别"),
    categories.map((c) => option(c, c)),
  );
  async function page(offset) {
    const token = ++generation,
      limit = 50;
    try {
      const { items, total } = await load({
        offset,
        limit,
        category: category.value,
        diff_only: diff.checked,
      });
      if (token !== generation) return;
      const open = (row) => caseDrawer(row, names, baseline);
      redraw = () =>
        replace(
          body,
          dataTable({
            rows: items,
            rowKey: "case_id",
            onRowClick: open,
            empty: "没有符合筛选条件的样本",
            columns: [
              {
                key: "case_id",
                label: "样本",
                render: (r) =>
                  button(r.case_id, (e) => {
                    e.stopPropagation();
                    open(r);
                  }),
              },
              { key: "category", label: "类别" },
              {
                key: "query",
                label: "问题",
                render: (r) => h("span", { class: "xp-query", title: r.query }, r.query),
              },
              ...summary.map((s) => ({
                key: s.system_id,
                label: s.name + (s === baseline ? " · 基准 F1" : " · F1"),
                align: "right",
                render: (r) => {
                  const result = r.results.find((x) => x.system_id === s.system_id);
                  if (result?.status === "failed") return h("span", { class: "xp-bad" }, "失败");
                  const value = result?.scores?.f1,
                    ref = r.results.find((x) => x.system_id === baseline?.system_id)?.scores?.f1;
                  if (!Number.isFinite(ref) || !Number.isFinite(value) || value === ref) return score(value);
                  return h(
                    "span",
                    {
                      class: value > ref ? "xp-good" : "xp-bad",
                      title: value > ref ? "高于基准" : "低于基准",
                    },
                    (value > ref ? "↑ " : "↓ ") + score(value),
                  );
                },
              })),
            ],
          }),
        );
      redraw();
      replace(
        foot,
        h(
          "span",
          { class: "muted" },
          total ? offset + 1 + "–" + (offset + items.length) + " / " + total + " 条" : "0 条",
        ),
        button("上一页", () => page(offset - limit), false, { disabled: !offset }),
        button("下一页", () => page(offset + limit), false, { disabled: offset + limit >= total }),
      );
    } catch (error) {
      if (token === generation) {
        redraw = null;
        replace(body, failure(error));
        replace(
          foot,
          button("重试", () => page(offset)),
        );
      }
    }
  }
  page(0);
  const node = panel({
    title: "逐题对比",
    subtitle: "选择样本查看召回记忆、参考答案与各项目的回答。",
    actions: h(
      "div",
      { class: "xp-controls" },
      h("label", { class: "xp-autoscroll" }, diff, "仅看分歧样本"),
      category,
    ),
    body,
    foot,
  });
  return { node, updateBaseline };
}

export async function render(ctx) {
  const ctrl = new AbortController(),
    api = client(ctrl.signal),
    demo = isPreviewMode(ctx);
  const id = ctx.params.experimentId;
  const root = h("div", { class: "stack" });
  root.destroy = () => ctrl.abort();
  try {
    const exp = demo ? readDemoState().experiments.find((e) => e.id === id) : await api.detail(id);
    if (!exp) throw Error("找不到此实验。");
    const results = demo ? demoResults(exp) : null;
    const [summary, groups] = demo
      ? [results.summary, results.groups]
      : await Promise.all([api.compare(id), api.compare(id, true)]).then((data) =>
          data.map((d) => d.items || []),
        );
    const key = summary.some((r) => Number.isFinite(r.judge)) ? "judge" : "f1",
      metric =
        key === "judge"
          ? exp.evaluator_config?.judge === "exact_match"
            ? "精确匹配率"
            : "Judge 得分"
          : "F1";
    function load(query) {
      if (!demo) return api.cases(id, query);
      const rows = results.cases.filter(
        (r) =>
          (!query.category || r.category === query.category) &&
          (!query.diff_only ||
            new Set(r.results.map((x) => JSON.stringify([x.status, x.prediction, x.scores]))).size > 1),
      );
      return { items: rows.slice(query.offset, query.offset + query.limit), total: rows.length };
    }
    root.append(
      head(
        "对比报告",
        exp.name + " · " + (exp.dataset_name || exp.dataset_id) + " / " + exp.split_name,
        link("返回观测", target(ctx, "/runs/" + encodeURIComponent(id))),
        link(
          "指标榜单",
          target(
            ctx,
            "/leaderboards?dataset=" +
              encodeURIComponent(exp.dataset_id) +
              "&split=" +
              encodeURIComponent(exp.split_name),
          ),
        ),
      ),
    );
    if (demo) root.append(previewBanner(ctx, "/runs"));
    const cases = casesPanel(summary, groups, load);
    root.append(
      summaryPanel(summary, cases.updateBaseline),
      h(
        "div",
        { class: "xp-chart-grid" },
        panel({
          title: metric + " 与检索延迟",
          subtitle: "横轴为 P50（毫秒），越靠左上方越好。",
          body: plot(
            summary.filter((x) => !x.diagnostic),
            groups.filter((x) => !x.diagnostic),
            key,
            false,
          ),
        }),
        panel({
          title: "各类别 " + metric,
          subtitle: "同一类问题下，比较各项目的得分。",
          body: plot(
            summary.filter((x) => !x.diagnostic),
            groups.filter((x) => !x.diagnostic),
            key,
            true,
          ),
        }),
      ),
      cases.node,
      proxy(),
    );
  } catch (error) {
    replace(
      root,
      head("对比报告", "仅比较同一数据集与切片。", link("返回实验列表", target(ctx, "/runs"))),
      failure(error),
      proxy(),
    );
  }
  return root;
}
