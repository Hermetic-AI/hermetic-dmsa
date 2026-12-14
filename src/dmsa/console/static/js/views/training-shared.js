// 训练板块共享：scope 候选、失败类型词表、地址栏同步与统一的提示块。

import { h } from "../dom.js";
import { api, describeError } from "../api.js";
import { num } from "../format.js";
import { emptyState } from "../components/empty.js";

/** 失败类型词表，与后端 FEEDBACK_KINDS 一一对应。 */
export const FEEDBACK_KINDS = [
  { id: "coarse_chunk", label: "切片过粗" },
  { id: "exact_miss", label: "精确命中缺失" },
  { id: "identifier_confusion", label: "标识符混淆" },
  { id: "missing_context", label: "上下文缺失" },
  { id: "missing_relation", label: "关系缺失" },
  { id: "missing_structure", label: "结构缺失" },
  { id: "redundancy", label: "证据冗余" },
  { id: "stale_evidence", label: "证据过期" },
  { id: "superseded_evidence", label: "证据被取代" },
  { id: "overclaimed_verification", label: "验证夸大" },
  { id: "unknown", label: "未知" },
];

/** 任务成败词表，与后端 OUTCOMES 一一对应。 */
export const OUTCOMES = [
  { id: "failure", label: "失败" },
  { id: "success", label: "成功" },
];

export const kindLabel = (kind) => FEEDBACK_KINDS.find((item) => item.id === kind)?.label || kind || "—";
export const outcomeLabel = (outcome) => OUTCOMES.find((item) => item.id === outcome)?.label || outcome || "—";

/** 读取 scope 候选：取自 /api/facets 的 scope_counts。 */
export async function loadScopeOptions(signal) {
  const facets = await api.get("/api/facets", { signal });
  return (facets.scope_counts || []).map((item) => ({ id: item.name, label: `${item.name} · ${num(item.count)}` }));
}

/** 初始 scope：深链优先，否则取第一个候选。 */
export const resolveScope = (query, options) => String(query.scope || "") || options[0]?.id || "";

/** scope 下拉框；深链给出的 scope 不在候选里时也保留。 */
export function scopeField(options, current, onChange) {
  const items =
    current && !options.some((item) => item.id === current)
      ? [{ id: current, label: `${current} · 深链` }, ...options]
      : options;
  return h(
    "div",
    { class: "field" },
    h("label", { class: "field-label", for: "scope-select" }, "scope"),
    h(
      "select",
      { class: "select", id: "scope-select", onchange: (event) => onChange(event.target.value) },
      items.map((item) => h("option", { value: item.id, selected: item.id === current }, item.label)),
    ),
  );
}

/** 只改地址栏不改视图：让当前 scope 与选中项可以直接分享。 */
export function syncQuery(path, patch) {
  const params = new URLSearchParams(window.location.hash.split("?")[1] || "");
  for (const [key, value] of Object.entries(patch)) {
    if (value === null || value === undefined || value === "") params.delete(key);
    else params.set(key, String(value));
  }
  const query = params.toString();
  window.history.replaceState(null, "", `#${path}${query ? `?${query}` : ""}`);
}

const alertBox = (kind, title, text) =>
  h("div", { class: `alert alert-${kind}` }, h("div", { class: "alert-title" }, title), text ? h("div", {}, text) : null);

/** 请求失败提示块。 */
export const errorAlert = (error) => alertBox("bad", "加载失败", describeError(error));

/** 能力未开启或需要人工介入时的提示块。 */
export const warnAlert = (title, text) => alertBox("warn", title, text);

/** 事实说明提示块。 */
export const infoAlert = (title, text) => alertBox("info", title, text);

/** 没有可选 scope 时的空状态。 */
export const noScopeState = () =>
  emptyState({ title: "没有可选 scope", hint: "库里还没有记忆切片；写入记忆后即可在此选择 scope。" });
