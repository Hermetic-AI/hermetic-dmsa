// 清单构建器共用构件：常量、表单字段、清单列、干扰项表单与生成结果。

import { h } from "../dom.js";
import { describeError } from "../api.js";
import { num, bytes, relative, datetime } from "../format.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { jsonView } from "../components/json.js";
import { icon } from "../icons.js";

export const KINDS = [
  { id: "lexical_lookalike", label: "词形近似" },
  { id: "failed_attempt", label: "失败尝试" },
  { id: "stale_version", label: "过期版本" },
  { id: "opposite_condition", label: "相反条件" },
  { id: "irrelevant", label: "无关噪声" },
];
export const MODES = [
  { id: "append", label: "追加" },
  { id: "replace", label: "替换" },
];
export const READONLY_HINT = "控制台以只读模式运行：未开启 --allow-writes，清单保存、新建与干扰项生成已禁用。";

export const field = (labelText, id, control) =>
  h("div", { class: "field" }, h("label", { class: "field-label", for: id }, labelText), control);
export const errorBox = (error) => h("div", { class: "alert alert-bad" }, h("div", {}, describeError(error)));
export const numberInput = (id, value, min, max) =>
  h("input", { class: "input", id, type: "number", min: String(min), max: String(max), value: String(value) });

/** 触发浏览器下载。 */
export function download(filename, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json;charset=utf-8" }));
  const link = h("a", { href: url, download: filename });
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/** 清单列表列定义。 */
export function manifestColumns() {
  return [
    { key: "manifest_id", label: "清单", render: (row) => h("span", { class: "cell-id" }, row.manifest_id) },
    { key: "valid", label: "校验", render: (row) => badge(row.valid ? "有效" : "无效", { kind: row.valid ? "ok" : "bad" }) },
    { key: "tasks", label: "任务", align: "right", render: (row) => num(row.tasks) },
    { key: "distractors", label: "干扰项", align: "right", render: (row) => num(row.distractors) },
    {
      key: "noise_counts",
      label: "噪声档位",
      render: (row) =>
        h(
          "div",
          { class: "tag-list" },
          Object.entries(row.noise_counts || {}).map(([level, count]) => h("span", { class: "chip" }, `${level} · ${num(count)}`)),
        ),
    },
    { key: "bytes", label: "大小", align: "right", render: (row) => bytes(row.bytes) },
    { key: "modified_at", label: "修改", render: (row) => h("span", { title: datetime(row.modified_at) }, relative(row.modified_at)) },
  ];
}

/** 干扰项生成表单：任务、条数、种子、模式与类型开关。 */
export function distractorForm({ taskInput, taskList, countInput, seedInput, modeSelect, kindBoxes, onGenerate }) {
  return [
    h(
      "div",
      { class: "form-grid" },
      field("任务 ID", "mb-task", h("div", { class: "stack" }, taskInput, taskList)),
      field("条数", "mb-count", countInput),
      field("种子", "mb-seed", seedInput),
      field("模式", "mb-mode", modeSelect),
      h(
        "div",
        { class: "field" },
        h("span", { class: "field-label" }, "类型"),
        h(
          "div",
          { class: "row-tight" },
          KINDS.map((kind, index) => h("label", { class: "check" }, kindBoxes[index], kind.label)),
        ),
      ),
    ),
    h(
      "div",
      { class: "row" },
      h("button", { class: "btn btn-primary", onclick: onGenerate }, icon("sparkles", { size: 15 }), "生成"),
      h("span", { class: "muted" }, "count 取 1–50，seed 为非负整数。"),
    ),
  ];
}

/** 生成结果：摘要、干扰项表格与更新后的任务。 */
export function distractorResult(data, task) {
  return h(
    "div",
    { class: "stack" },
    h(
      "div",
      { class: "alert alert-ok" },
      h("div", {}, `已为 ${data.task_id} 生成 ${num(data.generated.length)} 条干扰项（模式 ${data.mode}），该任务现有 ${num(data.task_distractors)} 条。`),
    ),
    dataTable({
      dense: true,
      maxHeight: 320,
      rowKey: (row, index) => String(index ?? row.text),
      columns: [
        { key: "kind", label: "类型", render: (row) => badge(row.kind, { kind: "neutral", dot: false }) },
        { key: "text", label: "文本", render: (row) => h("span", { class: "mono" }, row.text) },
      ],
      rows: data.generated || [],
      empty: emptyState({ title: "没有生成任何干扰项", hint: "检查 count 与 kinds。" }),
    }),
    task ? h("div", { class: "stack" }, h("div", { class: "chart-title" }, "更新后的任务"), jsonView(task, { maxHeight: 360 })) : null,
  );
}
