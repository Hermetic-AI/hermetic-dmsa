// 评测视图共享工具：类型徽章、指标展示、方向判定、口径徽章页头与错误提示。

import { h } from "../dom.js";
import { describeError } from "../api.js";
import { percent, metricValue, metricLabel } from "../format.js";
import { badge, officialBadge } from "../components/badge.js";
import { icon } from "../icons.js";

const KIND_LABELS = { coding: "编码代理", vertical: "纵向检索", selftest: "本地自测", generic: "通用" };
const KIND_TONES = { coding: "info", vertical: "accent", selftest: "ok", generic: "neutral" };
const RATIO_HINT = /(rate|recall|ndcg|mrr|map|accuracy|precision|f1|ratio|hit|pass|resolved|coverage)/i;
// 与后端 eval_index.higher_is_better 保持一致：延迟、token、成本、误导率越低越好。
const LOWER_IS_BETTER = ["misleading", "ms", "token", "cost", "error", "latency"];

/** 请求失败时仍必须展示口径徽章：与后端 with_official_badge 一致的最小载荷。 */
export const BADGE_FALLBACK = {
  official_score: null,
  evaluation_type: "unknown",
  badge: "本地代理指标 · 非官方成绩",
};

/** 是否是可安全转成数字的值。 */
export const isNumber = (value) =>
  value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));

/** 产物类型徽章。 */
export function kindBadge(kind) {
  return badge(KIND_LABELS[kind] || kind || "未知", { kind: KIND_TONES[kind] || "neutral" });
}

/** 指标是否为 0..1 的比例（同时满足名字语义与取值范围）。 */
export function isRatio(key, value) {
  const n = Number(value);
  return isNumber(value) && n >= 0 && n <= 1 && RATIO_HINT.test(String(key));
}

/** 指标值的统一显示：比例类显示百分比，其余按量级。 */
export function metricText(key, value) {
  if (!isNumber(value)) return "—";
  return isRatio(key, value) ? percent(value) : metricValue(value);
}

/** 指标方向：越高越好还是越低越好。 */
export function higherIsBetter(metric) {
  const lowered = String(metric ?? "").toLowerCase();
  return !LOWER_IS_BETTER.some((token) => lowered.includes(token));
}

/** 差分徽章：按指标方向把正负号映射成好/坏。 */
export function deltaBadge(delta, higher) {
  if (!isNumber(delta)) return h("span", { class: "dim" }, "—");
  const n = Number(delta);
  if (n === 0) return badge("±0", { kind: "neutral", dot: false });
  const good = higher ? n > 0 : n < 0;
  return badge(`${n > 0 ? "+" : "-"}${metricValue(Math.abs(n))}`, { kind: good ? "ok" : "bad", dot: false });
}

/** 关键指标芯片组。 */
export function headlineChips(headline, limit = 4) {
  const entries = Object.entries(headline || {}).filter(([, value]) => isNumber(value));
  if (!entries.length) return h("span", { class: "dim" }, "—");
  return h(
    "div",
    { class: "tag-list" },
    entries.slice(0, limit).map(([key, value]) =>
      h("span", { class: "chip", title: key }, `${metricLabel(key)} ${metricText(key, value)}`),
    ),
    entries.length > limit ? h("span", { class: "chip" }, `+${entries.length - limit}`) : null,
  );
}

/** 评测类型选项（去重排序）。 */
export function evaluationTypes(runs) {
  return Array.from(new Set((runs || []).map((run) => run.evaluation_type).filter(Boolean))).sort();
}

/** 全部运行的关键指标名并集。 */
export function headlineKeys(runs) {
  const keys = new Set();
  for (const run of runs || []) {
    for (const [key, value] of Object.entries(run.headline || {})) if (isNumber(value)) keys.add(key);
  }
  return Array.from(keys).sort();
}

/** arm × 噪声矩阵里出现过的数值指标名。 */
export function matrixMetrics(matrix) {
  const keys = new Set();
  for (const arm of Object.values(matrix || {})) {
    for (const cell of Object.values(arm || {})) {
      for (const [key, value] of Object.entries(cell || {})) if (isNumber(value)) keys.add(key);
    }
  }
  return Array.from(keys);
}

/** 评测页头：标题、说明与不可关闭的口径徽章。 */
export function evalHead({ title, lede, payload, actions }) {
  return h(
    "div",
    { class: "page-head" },
    h(
      "div",
      {},
      h("h1", {}, title),
      h("p", { class: "lede" }, lede),
      h("div", { class: "row-tight" }, officialBadge(payload || BADGE_FALLBACK)),
    ),
    h("div", { class: "actions" }, actions),
  );
}

/** 统一的错误提示。 */
export const errorAlert = (error) => h("div", { class: "alert alert-bad" }, h("div", {}, describeError(error)));

/** 刷新按钮。 */
export const refreshButton = (onclick) =>
  h("button", { class: "btn", onclick }, icon("refresh", { size: 15 }), "刷新");
