// 逐任务行的展示构件：字段优先级、单元格渲染与列键收集。

import { h } from "../dom.js";
import { num, truncate, metricLabel } from "../format.js";
import { kv, sectionTitle } from "../components/panel.js";
import { jsonView } from "../components/json.js";

export const PREFERRED = ["task_id", "question_id", "arm", "arms", "kind", "question_type", "noise", "level"];
export const EVIDENCE_FIELDS = [
  "evidence_ids",
  "evidence_classes",
  "gold",
  "gold_ids",
  "answer_session_ids",
  "n_gold",
  "first_gold_rank",
  "evidence_recall",
  "misleading_memory",
];
export const MAX_COLUMNS = 8;
/** 后端注入的定位元数据：不参与自动列收集，由表格与导出单独处理。 */
export const META_KEYS = ["row_index"];

/** 单元格：数字走等宽数字，数组 / 对象折叠成可悬停的短文本。 */
export function cell(value) {
  if (value === null || value === undefined) return h("span", { class: "dim" }, "—");
  if (typeof value === "number") return h("span", { class: "num" }, num(value, Number.isInteger(value) ? 0 : 3));
  if (typeof value === "boolean") return value ? "是" : "否";
  if (Array.isArray(value)) {
    const text = value.join(" ");
    return h("span", { class: "truncate", style: "max-width:220px;display:inline-block", title: text }, truncate(text, 40) || "—");
  }
  if (typeof value === "object") {
    const text = JSON.stringify(value);
    return h("span", { class: "mono truncate", style: "max-width:220px;display:inline-block", title: text }, truncate(text, 40));
  }
  const text = String(value);
  return h("span", { class: "truncate", style: "max-width:260px;display:inline-block", title: text }, truncate(text, 48));
}

/** 证据与金标字段：数组渲染成芯片组，其余回退到普通单元格。 */
export function evidenceCell(value) {
  if (Array.isArray(value)) {
    if (!value.length) return h("span", { class: "dim" }, "—");
    return h(
      "div",
      { class: "tag-list" },
      value.slice(0, 12).map((item) => h("span", { class: "chip", title: String(item) }, truncate(String(item), 28))),
      value.length > 12 ? h("span", { class: "chip" }, `+${value.length - 12}`) : null,
    );
  }
  return cell(value);
}

/** 当前页出现过的全部字段键：按 PREFERRED 优先级排序，不截断。 */
export function orderedKeys(items) {
  const keys = [];
  for (const item of items || []) {
    for (const key of Object.keys(item || {})) {
      if (!META_KEYS.includes(key) && !keys.includes(key)) keys.push(key);
    }
  }
  const rank = (key) => {
    const index = PREFERRED.indexOf(key);
    return index === -1 ? PREFERRED.length : index;
  };
  return keys.sort((a, b) => rank(a) - rank(b));
}

/** 表格列键：截断到 MAX_COLUMNS，避免宽产物把表格撑爆。 */
export const columnKeys = (items) => orderedKeys(items).slice(0, MAX_COLUMNS);

/** 行抽屉正文：证据与金标字段高亮 + 原始行 JSON。 */
export function rowDrawerBody(row) {
  const evidence = EVIDENCE_FIELDS.filter((key) => {
    const value = row[key];
    return value !== undefined && value !== null && !(Array.isArray(value) && !value.length);
  });
  return h(
    "div",
    { class: "stack" },
    evidence.length
      ? h(
          "div",
          { class: "stack" },
          sectionTitle("证据与金标", { hint: "来自产物的原始字段" }),
          kv(evidence.map((key) => [metricLabel(key), evidenceCell(row[key])])),
        )
      : null,
    h("div", { class: "stack" }, sectionTitle("原始行"), jsonView(row, { maxHeight: 480 })),
  );
}
