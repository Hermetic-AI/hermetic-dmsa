// 逐任务行「送入标注」：样本标识与查询派生、导入请求、结果提示与跳转。
// 契约：只调用已实现的 POST /api/training/import-eval-case（写能力），
// 请求体为 {run_id, scope, row_index, case_id?, query?}；
// 后端错误（未知 run、行序越界、缺少查询正文）一律通过 toast 与回调上抛，绝不吞掉。

import { h } from "../dom.js";
import { api, describeError } from "../api.js";
import { num } from "../format.js";
import { toast } from "../components/toast.js";

// 与后端 training_import 保持一致：行内可作为样本标识 / 查询正文的字段优先级。
export const CASE_ID_FIELDS = ["case_id", "task_id", "question_id", "id"];
export const QUERY_FIELDS = ["query", "question", "prompt", "case.query", "task.query"];

/** 按 ``父.子`` 路径取出非空文本；缺失、非文本或空白时返回空串。 */
function lookup(row, field) {
  let value = row;
  for (const part of field.split(".")) {
    if (!value || typeof value !== "object") return "";
    value = value[part];
  }
  return typeof value === "string" && value.trim() ? value.trim() : "";
}

/** 按字段优先级取第一个非空文本。 */
export function firstText(row, fields) {
  for (const field of fields) {
    const found = lookup(row, field);
    if (found) return found;
  }
  return "";
}

/** 行内声明的样本标识；没有可用字段时返回空串。 */
export const rowCaseId = (row) => firstText(row, CASE_ID_FIELDS);

/** 行内可派生的查询正文；没有时返回空串，由后端报错而不是拿标识冒充查询。 */
export const rowQuery = (row) => firstText(row, QUERY_FIELDS);

/**
 * scope 下拉框：候选来自 /api/facets 的 scope_counts，发送的是 name 字符串。
 * @param {Array<{id: string, label: string}>} options
 * @param {string} current
 * @param {(value: string) => void} onChange
 * @returns {HTMLElement}
 */
export function scopeSelect(options, current, onChange) {
  return h(
    "div",
    { class: "field" },
    h("label", { class: "field-label", for: "row-scope" }, "标注 scope"),
    h(
      "select",
      { class: "select", id: "row-scope", onchange: (event) => onChange(event.target.value) },
      options.length
        ? options.map((item) => h("option", { value: item.id, selected: item.id === current }, item.label))
        : h("option", { value: "" }, "没有可选 scope"),
    ),
  );
}

/**
 * 「送入标注」按钮：无法安全定位该行时禁用，并在 title 里说明原因。
 * @param {{addressable: boolean, onSend: (button: HTMLElement) => void}} options
 * @returns {HTMLElement}
 */
export function sendButton({ addressable, onSend }) {
  return h(
    "button",
    {
      class: "btn btn-sm",
      disabled: !addressable,
      title: addressable
        ? "导入为可标注轨迹并跳转标注工作台"
        : "当前有筛选条件且该行没有样本标识，无法安全定位；请清空筛选后重试",
      onclick: (event) => {
        event.stopPropagation();
        onSend(event.currentTarget);
      },
    },
    "送入标注",
  );
}

/**
 * 构造「送入标注」发送器。
 * @param {{runId: string, signal?: AbortSignal, navigate?: (path: string) => void,
 *          getScope: () => string, onError?: (error: any) => void}} options
 * @returns {(row: any, rowIndex: number | null, button?: HTMLElement) => Promise<any>}
 */
export function createLabelingSender({ runId, signal, navigate, getScope, onError }) {
  return async function send(row, rowIndex, button) {
    const body = { run_id: runId, scope: getScope() };
    if (Number.isInteger(rowIndex)) body.row_index = rowIndex;
    const caseId = rowCaseId(row);
    if (caseId) body.case_id = caseId;
    const query = rowQuery(row);
    if (query) body.query = query;
    if (button) button.disabled = true;
    try {
      const result = await api.post("/api/training/import-eval-case", body, { signal });
      const scope = result.scope || body.scope;
      toast(
        `已导入为可标注轨迹 ${result.trace_id}：命中 ${num((result.hits || []).length)} 条，仍需人工逐条确认标签`,
        { kind: "ok" },
      );
      const target = `/training/labeling?scope=${encodeURIComponent(scope)}&trace_id=${encodeURIComponent(result.trace_id)}`;
      if (typeof navigate === "function") navigate(target);
      else window.location.hash = `#${target}`;
      return result;
    } catch (error) {
      toast(describeError(error), { kind: "bad" });
      if (typeof onError === "function") onError(error);
      return null;
    } finally {
      if (button) button.disabled = false;
    }
  };
}
