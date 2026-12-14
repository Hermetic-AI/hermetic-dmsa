// 评测运行列表视图：类型与关键字筛选、产物摘要表、多选对比与口径徽章。

import { h, replace } from "../dom.js";
import { api, abortScope } from "../api.js";
import { num, bytes, datetime, relative } from "../format.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { icon } from "../icons.js";
import {
  evalHead,
  errorAlert,
  evaluationTypes,
  headlineChips,
  headlineKeys,
  kindBadge,
  refreshButton,
} from "./eval-shared.js";
import { exportActions, markdownDocument, toCsv } from "./eval-export.js";

export const meta = { title: "评测运行", group: "评测", description: "本地产物索引、指标摘要与多运行对比" };

const KINDS = [
  { id: "", label: "全部类型" },
  { id: "coding", label: "编码代理" },
  { id: "vertical", label: "纵向检索" },
  { id: "selftest", label: "本地自测" },
  { id: "generic", label: "通用" },
];
const MIN_COMPARE = 2;
const MAX_COMPARE = 8;

export async function render(ctx) {
  const scope = abortScope();
  const state = {
    filters: {
      kind: ctx.query.kind || "",
      evaluation_type: ctx.query.evaluation_type || "",
      q: ctx.query.q || "",
    },
    runs: [],
    types: [],
    selected: new Set(
      String(ctx.query.ids || "")
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  };

  const root = h("div", { class: "stack" });
  const head = h("div", {});
  const toolbar = h("div", {});
  const body = h("div", { class: "stack" });
  const foot = h("div", { class: "row" });
  root.append(head, toolbar, panel({ span: 12, title: "评测产物", subtitle: "按修改时间倒序；点击行查看完整评测过程", flush: true, body, foot }));
  replace(body, skeleton({ rows: 6, height: 22 }));

  const toggle = (runId, checked) => {
    if (checked) state.selected.add(runId);
    else state.selected.delete(runId);
    drawFoot();
  };

  const toggleAll = (checked) => {
    for (const run of state.runs) {
      if (checked) state.selected.add(run.run_id);
      else state.selected.delete(run.run_id);
    }
    draw();
  };

  const drawFoot = () => {
    const ids = Array.from(state.selected);
    const valid = ids.length >= MIN_COMPARE && ids.length <= MAX_COMPARE;
    replace(
      foot,
      h("span", { class: "muted" }, `共 ${num(state.runs.length)} 个产物 · 已选 ${ids.length} 个`),
      h("span", { class: "push" }),
      valid ? null : h("span", { class: "dim" }, `选择 ${MIN_COMPARE}–${MAX_COMPARE} 个运行后可对比`),
      h("button", { class: "btn btn-sm", disabled: !state.runs.length, onclick: () => toggleAll(true) }, "全选本页"),
      h("button", { class: "btn btn-sm btn-ghost", disabled: !ids.length, onclick: () => toggleAll(false) }, "清空选择"),
      h(
        "button",
        {
          class: "btn btn-sm btn-primary",
          disabled: !valid,
          onclick: () => ctx.navigate(`/eval/compare?ids=${ids.map(encodeURIComponent).join(",")}`),
        },
        icon("compare", { size: 14 }),
        "对比所选",
      ),
    );
  };

  const filterText = () => {
    const parts = Object.entries(state.filters).filter(([, value]) => value);
    return parts.length ? parts.map(([key, value]) => `${key}=${value}`).join(" · ") : "无";
  };

  const exportColumns = () => [
    { key: "run_id", label: "run_id" },
    { key: "file", label: "文件" },
    { key: "kind", label: "类型" },
    { key: "evaluation_type", label: "评测类型", get: (row) => row.evaluation_type || "unknown" },
    { key: "dataset", label: "数据集", get: (row) => row.run_metadata?.dataset || row.run_metadata?.manifest || "" },
    { key: "git_commit", label: "git commit", get: (row) => row.run_metadata?.git_commit || "" },
    { key: "row_count", label: "行数" },
    { key: "size_bytes", label: "体积" },
    { key: "modified_at", label: "修改时间", get: (row) => datetime(row.modified_at) },
    ...headlineKeys(state.runs).map((key) => ({ key, label: key, get: (row) => row.headline?.[key] ?? "" })),
  ];

  const exportBar = () =>
    exportActions({
      base: "dmsa-eval-runs",
      count: () => state.runs.length,
      csv: () => toCsv(exportColumns(), state.runs),
      markdown: () =>
        markdownDocument({
          title: "评测运行",
          meta: [
            ["筛选", filterText()],
            ["运行数", num(state.runs.length)],
          ],
          sections: [{ heading: "评测产物", columns: exportColumns(), records: state.runs }],
        }),
    });

  const draw = () => {
    replace(
      body,
      dataTable({
        dense: true,
        maxHeight: 560,
        rowKey: (row) => row.run_id,
        onRowClick: (row) => ctx.navigate(`/eval/runs/${encodeURIComponent(row.run_id)}`),
        columns: [
          {
            key: "select",
            label: "选择",
            className: "col-actions",
            render: (row) =>
              h("input", {
                type: "checkbox",
                checked: state.selected.has(row.run_id),
                title: "加入对比",
                onclick: (event) => event.stopPropagation(),
                onchange: (event) => toggle(row.run_id, event.target.checked),
              }),
          },
          { key: "run_id", label: "run_id", render: (row) => h("span", { class: "cell-id", title: row.file }, row.run_id) },
          { key: "kind", label: "类型", render: (row) => kindBadge(row.kind) },
          {
            key: "evaluation_type",
            label: "评测类型",
            render: (row) =>
              h(
                "span",
                { class: "truncate", style: "max-width:220px;display:inline-block", title: row.evaluation_type || "" },
                row.evaluation_type || "unknown",
              ),
          },
          { key: "headline", label: "关键指标", render: (row) => headlineChips(row.headline, 4) },
          { key: "row_count", label: "行数", align: "right", render: (row) => num(row.row_count) },
          { key: "size_bytes", label: "体积", align: "right", render: (row) => bytes(row.size_bytes) },
          {
            key: "modified_at",
            label: "修改时间",
            render: (row) => h("span", { title: datetime(row.modified_at) }, relative(row.modified_at)),
          },
        ],
        rows: state.runs,
        empty: emptyState({
          title: "没有匹配的评测产物",
          hint: "放宽筛选条件，或在 benchmarks/results 下生成新的产物。",
          action: h("a", { class: "btn btn-sm", href: "#/eval/launch" }, "发起评测"),
        }),
      }),
    );
    drawFoot();
  };

  const load = async () => {
    replace(body, skeleton({ rows: 6, height: 22 }));
    try {
      const data = await api.get("/api/eval/runs", { query: state.filters, signal: scope.signal });
      state.runs = data.runs || [];
      draw();
    } catch (error) {
      replace(body, errorAlert(error));
    }
  };

  const drawToolbar = () => {
    const inputs = {};
    const field = (key, labelText, control) =>
      h(
        "div",
        { class: "field" },
        h("label", { class: "field-label", for: `f-${key}` }, labelText),
        (inputs[key] = control),
      );
    const select = (key, labelText, options) =>
      field(
        key,
        labelText,
        h(
          "select",
          { class: "select", id: `f-${key}` },
          options.map((option) =>
            h("option", { value: option.id, selected: (state.filters[key] || "") === option.id }, option.label),
          ),
        ),
      );
    const apply = () => {
      for (const [key, node] of Object.entries(inputs)) {
        const value = node.value.trim();
        if (value) state.filters[key] = value;
        else delete state.filters[key];
      }
      load();
    };
    const reset = () => {
      state.filters = {};
      drawToolbar();
      load();
    };
    replace(
      toolbar,
      panel({
        span: 12,
        title: "筛选",
        subtitle: "类型与关键字可组合；关键字匹配 run_id、文件、类型、元数据与指标名",
        actions: exportBar(),
        body: [
          h(
            "div",
            { class: "toolbar" },
            select("kind", "产物类型", KINDS),
            select(
              "evaluation_type",
              "评测类型",
              [{ id: "", label: "全部评测类型" }, ...state.types.map((item) => ({ id: item, label: item }))],
            ),
            field(
              "q",
              "关键字",
              h("input", {
                class: "input",
                id: "f-q",
                value: state.filters.q || "",
                placeholder: "run_id / 数据集 / 指标名",
              }),
            ),
          ),
          h(
            "div",
            { class: "row" },
            h("button", { class: "btn btn-primary", onclick: apply }, icon("search", { size: 15 }), "查询"),
            h("button", { class: "btn btn-ghost", onclick: reset }, "重置"),
          ),
        ],
      }),
    );
  };

  let catalog;
  try {
    catalog = await api.get("/api/eval/runs", { signal: scope.signal });
  } catch (error) {
    replace(head, evalHead({ title: "评测运行", lede: "本地产物索引。", payload: null, actions: [refreshButton(() => ctx.refresh())] }));
    replace(body, errorAlert(error));
    return root;
  }
  state.types = evaluationTypes(catalog.runs);

  replace(
    head,
    evalHead({
      title: "评测运行",
      lede: "产物索引来自 benchmarks/results；所有指标都是本地代理指标，逐任务行按需分页读取。",
      payload: catalog,
      actions: [
        h("a", { class: "btn", href: "#/eval/leaderboard" }, "指标榜单"),
        h("a", { class: "btn btn-primary", href: "#/eval/launch" }, "发起评测"),
        refreshButton(() => load()),
      ],
    }),
  );

  drawToolbar();
  if (Object.keys(state.filters).length) {
    await load();
  } else {
    state.runs = catalog.runs || [];
    draw();
  }
  return root;
}
