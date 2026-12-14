// 发起评测：参数矩阵构建器（网格轴、笛卡尔组合计数与批量排队）。
// 契约：只调用 POST /api/eval/jobs/matrix（任务能力），请求体 {template, base, grid, max_jobs}；
// grid 的每个键必须是非空数组，max_jobs 收敛到 1..32；响应里的 rejected 全部展示，绝不静默丢弃。

import { h, replace } from "../dom.js";
import { api, describeError } from "../api.js";
import { num } from "../format.js";
import { panel } from "../components/panel.js";
import { tabs } from "../components/tabs.js";
import { emptyState } from "../components/empty.js";
import { toast } from "../components/toast.js";
import { icon } from "../icons.js";
import { canJob } from "../store.js";
import { buildField } from "./eval-launch-fields.js";
import { matrixResult } from "./eval-launch-matrix-result.js";

const MAX_JOBS_CAP = 32;
const DEFAULT_MAX_JOBS = 8;

/** 逗号分隔标量 → 轴取值；整数轴里无法解析的项保留原文，让后端把它列进 rejected。 */
function parseAxis(raw, integer) {
  return String(raw || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean)
    .map((item) => {
      if (!integer) return item;
      const parsed = Number.parseInt(item, 10);
      return Number.isInteger(parsed) && String(parsed) === item ? parsed : item;
    });
}

/** 构造某个选项的网格轴控件：enum 用多选框，其余用逗号分隔标量。 */
function gridControl(key, spec, disabled, onChange) {
  if (spec.type === "enum") {
    const boxes = (spec.choices || []).map((choice) => {
      const box = h("input", { type: "checkbox", value: choice, disabled, onchange: onChange });
      return { value: choice, box, node: h("label", { class: "check" }, box, choice) };
    });
    return {
      node: h(
        "div",
        { class: "field" },
        h("div", { class: "field-label" }, `${key} 网格`),
        h("div", { class: "row-tight" }, boxes.map((item) => item.node)),
        h("div", { class: "dim" }, "每个勾选的取值生成一个组合"),
      ),
      read: () => boxes.filter((item) => item.box.checked).map((item) => item.value),
    };
  }
  const id = `matrix-grid-${key}`;
  const integer = spec.type === "int" || spec.type === "int_list";
  const input = h("input", { class: "input", id, disabled, placeholder: integer ? "1, 5, 10" : "a, b", oninput: onChange });
  const hint =
    spec.type === "int" || spec.type === "int_list"
      ? `逗号分隔整数（${spec.min}–${spec.max}），每个取值生成一个组合`
      : "逗号分隔标量，每个取值生成一个组合";
  return {
    node: h("div", { class: "field" }, h("label", { class: "field-label", for: id }, `${key} 网格`), input, h("div", { class: "dim" }, hint)),
    read: () => parseAxis(input.value, integer),
  };
}

/** 构造单个选项行：勾选后该参数进入网格，否则作为固定值（base）。 */
function optionRow(key, spec, row, disabled, onChange) {
  if (spec.type === "name") {
    row.fixed = true;
    return h(
      "div",
      { class: "field" },
      h("div", { class: "field-label" }, key),
      h("div", { class: "dim" }, "输出名由后端按组合序号生成唯一文件名，不参与矩阵。"),
    );
  }
  const slot = h("div", {});
  const grid = gridControl(key, spec, disabled, onChange);
  const base = buildField(key, spec, { idPrefix: "matrix-base", disabled });
  row.readGrid = grid.read;
  row.readBase = base.read;
  const toggle = h("input", {
    type: "checkbox",
    checked: row.on,
    disabled,
    onchange: () => {
      row.on = toggle.checked;
      replace(slot, row.on ? grid.node : base.node);
      onChange();
    },
  });
  replace(slot, row.on ? grid.node : base.node);
  return h("div", { class: "stack" }, h("label", { class: "check" }, toggle, `把 ${key} 加入网格`), slot);
}

/**
 * 构造参数矩阵面板。
 * @param {{templates: any[], templateKey: string, signal?: AbortSignal,
 *          onTemplateChange?: (key: string) => void, onQueued?: (jobs: any[]) => void}} options
 * @returns {{node: HTMLElement, redraw: () => void}}
 */
export function matrixSection({ templates, templateKey, signal, onTemplateChange, onQueued }) {
  const state = { templateKey, rows: {} };
  const rowsBox = h("div", { class: "stack" });
  const summaryBox = h("div", { class: "stack" });
  const resultBox = h("div", { class: "stack" });
  const maxJobsInput = h("input", {
    class: "input",
    id: "matrix-max-jobs",
    type: "number",
    min: 1,
    max: MAX_JOBS_CAP,
    step: 1,
    value: String(DEFAULT_MAX_JOBS),
    disabled: !canJob(),
    oninput: () => drawSummary(),
  });
  const box = h("div", { style: { "--span": "6" } });

  const readMaxJobs = () => {
    const parsed = Number.parseInt(maxJobsInput.value, 10);
    if (!Number.isInteger(parsed) || parsed < 1) return DEFAULT_MAX_JOBS;
    return Math.min(MAX_JOBS_CAP, parsed);
  };

  /** 读取网格轴；同时返回已启用但没有任何取值的轴。 */
  const collect = () => {
    const grid = {};
    const empty = [];
    for (const [key, row] of Object.entries(state.rows)) {
      if (!row.on || typeof row.readGrid !== "function") continue;
      const values = row.readGrid();
      if (values.length) grid[key] = values;
      else empty.push(key);
    }
    return { grid, empty };
  };

  /** 读取固定值：未进入网格的选项；输出名由后端生成，不发送。 */
  const readBase = () => {
    const base = {};
    for (const [key, row] of Object.entries(state.rows)) {
      if (row.on || row.fixed || typeof row.readBase !== "function") continue;
      base[key] = row.readBase();
    }
    return base;
  };

  const countOf = (grid) => Object.values(grid).reduce((total, values) => total * values.length, 1);

  const drawSummary = () => {
    const { grid, empty } = collect();
    const total = countOf(grid);
    const limit = readMaxJobs();
    const raw = Number.parseInt(maxJobsInput.value, 10);
    replace(
      summaryBox,
      h(
        "div",
        { class: "row-tight" },
        h("span", { class: "chip" }, `笛卡尔组合 ${num(total)} 个`),
        h("span", { class: "chip" }, `本次最多排队 ${num(limit)} 个`),
        h("span", { class: "chip" }, `硬上限 ${MAX_JOBS_CAP}`),
      ),
      empty.length
        ? h("div", { class: "alert alert-warn" }, h("div", {}, `网格参数 ${empty.join("、")} 还没有取值：每个网格至少需要一个值。`))
        : null,
      Number.isInteger(raw) && raw > MAX_JOBS_CAP
        ? h("div", { class: "alert alert-warn" }, h("div", {}, `max_jobs 已按硬上限 ${MAX_JOBS_CAP} 收敛。`))
        : null,
      total > limit
        ? h(
            "div",
            { class: "alert alert-warn" },
            h("div", {}, `组合数 ${num(total)} 超过 max_jobs=${num(limit)}：超出部分不会入队，后端会把它列在 rejected 里。`),
          )
        : null,
      !Object.keys(grid).length ? h("div", { class: "dim" }, "还没有启用任何网格轴：当前只会按固定值排 1 个任务。") : null,
    );
  };

  const buildRows = () => {
    const template = templates.find((item) => item.key === state.templateKey);
    state.rows = {};
    const nodes = [];
    for (const [key, spec] of Object.entries(template?.options || {})) {
      const row = { on: false, fixed: false };
      state.rows[key] = row;
      nodes.push(optionRow(key, spec, row, !canJob(), drawSummary));
    }
    replace(rowsBox, nodes.length ? nodes : emptyState({ title: "没有可用模板", hint: "白名单模板清单为空。" }));
  };

  const submit = async () => {
    if (!canJob()) return;
    const template = templates.find((item) => item.key === state.templateKey);
    if (!template) return;
    const { grid, empty } = collect();
    if (empty.length) {
      toast(`网格参数 ${empty.join("、")} 至少需要一个取值`, { kind: "warn" });
      return;
    }
    const body = { template: template.key, base: readBase(), grid, max_jobs: readMaxJobs() };
    try {
      const response = await api.post("/api/eval/jobs/matrix", body, { signal });
      replace(resultBox, matrixResult(response));
      const jobs = Array.isArray(response?.jobs) ? response.jobs : [];
      const rejected = Array.isArray(response?.rejected) ? response.rejected : [];
      toast(
        `已排队 ${num(jobs.length)} 个任务${rejected.length ? `，${num(rejected.length)} 个组合被拒绝` : ""}`,
        { kind: rejected.length ? "warn" : "ok" },
      );
      if (typeof onQueued === "function") onQueued(jobs);
    } catch (error) {
      toast(describeError(error), { kind: "bad" });
    }
  };

  const redraw = () => {
    buildRows();
    drawSummary();
    replace(
      box,
      panel({
        span: 6,
        title: "参数矩阵",
        subtitle: "按网格展开笛卡尔积并批量排队；并发 1，按入队顺序串行执行",
        actions: tabs({
          items: templates.map((item) => ({ id: item.key, label: item.title })),
          active: state.templateKey,
          onChange: (key) => {
            if (key === state.templateKey) return;
            state.templateKey = key;
            replace(resultBox);
            if (typeof onTemplateChange === "function") onTemplateChange(key);
          },
        }),
        body: [
          rowsBox,
          h(
            "div",
            { class: "field" },
            h("label", { class: "field-label", for: "matrix-max-jobs" }, "max_jobs"),
            maxJobsInput,
            h("div", { class: "dim" }, `本次最多入队的组合数，1–${MAX_JOBS_CAP}，默认 ${DEFAULT_MAX_JOBS}`),
          ),
          summaryBox,
          canJob()
            ? h(
                "div",
                { class: "row" },
                h("button", { class: "btn btn-primary", onclick: submit }, icon("play", { size: 15 }), "批量排队"),
                h("span", { class: "muted" }, "被拒绝的组合不会入队，也不会静默丢弃：全部列在下方。"),
              )
            : h(
                "div",
                { class: "alert alert-warn" },
                h("div", {}, "任务能力未开启：控制台未以 --allow-jobs 启动，无法发起参数矩阵。网格与固定值仅供查看。"),
              ),
          resultBox,
        ],
      }),
    );
  };

  redraw();
  return { node: box, redraw };
}
