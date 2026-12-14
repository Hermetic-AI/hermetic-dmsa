// 评测运行对比视图：以首个运行为基线的代理指标差分表与逐指标柱图。

import { h, replace } from "../dom.js";
import { api, abortScope } from "../api.js";
import { num, datetime, relative, metricLabel, truncate } from "../format.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { barChart } from "../charts/bar.js";
import { icon } from "../icons.js";
import {
  evalHead,
  errorAlert,
  deltaBadge,
  higherIsBetter,
  kindBadge,
  metricText,
  refreshButton,
} from "./eval-shared.js";
import { exportActions } from "./eval-export.js";
import { compareExport } from "./eval-compare-export.js";

export const meta = { title: "运行对比", group: "评测", description: "以首个运行为基线的代理指标差分" };

const MIN_RUNS = 2;
const MAX_RUNS = 8;
const MAX_CHARTS = 6;

const parseIds = (raw) =>
  Array.from(new Set(String(raw || "").split(",").map((item) => item.trim()).filter(Boolean)));

export async function render(ctx) {
  const scope = abortScope();
  const state = { ids: parseIds(ctx.query.ids), catalog: [], payload: null };
  const root = h("div", { class: "stack" });
  const head = h("div", {});
  const picker = h("div", {});
  const body = h("div", { class: "stack" });
  root.append(head, picker, body);
  replace(body, skeleton({ rows: 5, height: 80 }));

  const setIds = (ids) => {
    state.ids = ids;
    ctx.navigate(ids.length ? `/eval/compare?ids=${ids.map(encodeURIComponent).join(",")}` : "/eval/compare");
  };

  const exportBar = () =>
    exportActions({
      base: "dmsa-eval-compare",
      suffix: state.ids.join("-"),
      // 选择器面板在取数之前绘制：导出内容必须等到点击时再按当前载荷构造。
      count: () => compareExport(state.payload, state.ids).count,
      csv: () => compareExport(state.payload, state.ids).csv(),
      markdown: () => compareExport(state.payload, state.ids).markdown(),
    });

  const drawPicker = () => {
    const available = state.catalog.filter((run) => !state.ids.includes(run.run_id));
    const select = h(
      "select",
      {
        class: "select",
        id: "compare-add",
        onchange: (event) => {
          const value = event.target.value;
          if (value) setIds([...state.ids, value]);
        },
      },
      h("option", { value: "" }, available.length ? "添加运行…" : "没有可添加的运行"),
      available.map((run) => h("option", { value: run.run_id }, `${run.run_id} · ${run.evaluation_type || "unknown"}`)),
    );
    replace(
      picker,
      panel({
        span: 12,
        title: "参与对比的运行",
        subtitle: `第一个运行为基线；需要 ${MIN_RUNS}–${MAX_RUNS} 个`,
        actions: exportBar(),
        body: [
          h(
            "div",
            { class: "tag-list" },
            state.ids.length
              ? state.ids.map((id, index) =>
                  h(
                    "span",
                    { class: "chip" },
                    index === 0 ? `基线 · ${id}` : id,
                    h(
                      "button",
                      { class: "btn btn-sm btn-ghost", title: "移除", onclick: () => setIds(state.ids.filter((item) => item !== id)) },
                      icon("x", { size: 12 }),
                    ),
                  ),
                )
              : h("span", { class: "dim" }, "尚未选择运行"),
          ),
          h(
            "div",
            { class: "row" },
            h("div", { class: "field", style: "min-width:320px" }, h("label", { class: "field-label", for: "compare-add" }, "添加运行"), select),
            h("span", { class: "push" }),
            h("button", { class: "btn btn-sm btn-ghost", disabled: !state.ids.length, onclick: () => setIds([]) }, "清空"),
            refreshButton(() => load()),
          ),
        ],
      }),
    );
  };

  const draw = () => {
    const payload = state.payload || {};
    const runs = payload.runs || [];
    const baseline = runs.find((run) => run.run_id === payload.baseline) || runs[0] || {};
    const others = runs.filter((run) => run.run_id !== baseline.run_id);
    const deltas = payload.deltas || {};
    const metrics = Object.keys(deltas);

    const runColumns = [
      { key: "run_id", label: "run_id", render: (row) => h("span", { class: "cell-id" }, row.run_id) },
      { key: "kind", label: "类型", render: (row) => kindBadge(row.kind) },
      { key: "evaluation_type", label: "评测类型", render: (row) => row.evaluation_type || "unknown" },
      { key: "row_count", label: "行数", align: "right", render: (row) => num(row.row_count) },
      {
        key: "modified_at",
        label: "修改时间",
        render: (row) => h("span", { title: datetime(row.modified_at) }, relative(row.modified_at)),
      },
    ];

    const deltaColumns = [
      {
        key: "metric",
        label: "指标",
        render: (row) => h("div", {}, h("div", {}, metricLabel(row.metric)), h("div", { class: "dim mono" }, row.metric)),
      },
      {
        key: "direction",
        label: "方向",
        render: (row) =>
          badge(higherIsBetter(row.metric) ? "越高越好" : "越低越好", {
            kind: higherIsBetter(row.metric) ? "ok" : "warn",
            dot: false,
          }),
      },
      {
        key: "baseline",
        label: `基线 · ${truncate(baseline.run_id, 24)}`,
        align: "right",
        render: (row) => h("span", { class: "num" }, metricText(row.metric, baseline.headline?.[row.metric])),
      },
      ...others.map((run) => ({
        key: run.run_id,
        label: truncate(run.run_id, 24),
        align: "right",
        render: (row) =>
          h(
            "div",
            { class: "row-tight" },
            h("span", { class: "num" }, metricText(row.metric, run.headline?.[row.metric])),
            deltaBadge(row.deltas?.[run.run_id], higherIsBetter(row.metric)),
          ),
      })),
    ];

    const charts = metrics.slice(0, MAX_CHARTS).map((metric) =>
      panel({
        span: 4,
        title: metricLabel(metric),
        subtitle: higherIsBetter(metric) ? "越高越好" : "越低越好",
        body: barChart({
          data: runs
            .map((run) => ({ label: truncate(run.run_id, 18), value: Number(run.headline?.[metric]) }))
            .filter((item) => Number.isFinite(item.value)),
          height: 180,
          format: (value) => metricText(metric, value),
          maxBars: MAX_RUNS,
        }),
      }),
    );

    replace(
      body,
      panel({
        span: 12,
        title: "参与运行",
        subtitle: "基线是 ids 的第一个 run",
        flush: true,
        body: dataTable({
          dense: true,
          rowKey: (row) => row.run_id,
          onRowClick: (row) => ctx.navigate(`/eval/runs/${encodeURIComponent(row.run_id)}`),
          columns: runColumns,
          rows: runs,
          empty: emptyState({ title: "没有可对比的运行", hint: "在上方添加运行后重试。" }),
        }),
      }),
      panel({
        span: 12,
        title: "指标差分",
        subtitle: "差分 = 目标运行 − 基线；颜色按指标方向判定好坏",
        flush: true,
        body: dataTable({
          dense: true,
          rowKey: (row) => row.metric,
          columns: deltaColumns,
          rows: metrics.map((metric) => ({ metric, deltas: deltas[metric] || {} })),
          empty: emptyState({ title: "没有共同指标", hint: "这些运行之间没有可比较的关键指标。" }),
        }),
      }),
      ...(charts.length
        ? charts
        : [panel({ span: 12, title: "逐指标对比", body: emptyState({ title: "没有可绘制的指标", hint: "至少需要两个运行共享同一指标。" }) })]),
    );
  };

  const load = async () => {
    replace(body, skeleton({ rows: 5, height: 80 }));
    if (state.ids.length < MIN_RUNS || state.ids.length > MAX_RUNS) {
      replace(
        body,
        h(
          "div",
          { class: "alert alert-warn" },
          h("div", {}, `请选择 ${MIN_RUNS}–${MAX_RUNS} 个运行后对比；当前 ${state.ids.length} 个。`),
        ),
      );
      return;
    }
    try {
      state.payload = await api.get("/api/eval/compare", { query: { ids: state.ids.join(",") }, signal: scope.signal });
      draw();
    } catch (error) {
      replace(body, errorAlert(error));
    }
  };

  let catalog;
  try {
    catalog = await api.get("/api/eval/runs", { signal: scope.signal });
  } catch (error) {
    replace(head, evalHead({ title: "运行对比", lede: "无法读取产物索引。", payload: null, actions: [refreshButton(() => ctx.refresh())] }));
    replace(body, errorAlert(error));
    return root;
  }
  state.catalog = catalog.runs || [];

  replace(
    head,
    evalHead({
      title: "运行对比",
      lede: "所有差分都基于本地代理指标；对比结果永远不是官方成绩。",
      payload: state.payload || catalog,
      actions: [h("a", { class: "btn", href: "#/eval/runs" }, "返回列表"), refreshButton(() => ctx.refresh())],
    }),
  );

  drawPicker();
  await load();
  return root;
}
