// 面板与统计卡：panel / stat / kv / sectionTitle。
// 契约：全部返回已构建好的 DOM 元素，不发请求、不读写全局状态；缺参数时渲染为空而不是抛错。
// - panel({title, subtitle, actions, body, foot, className, span, flush, interactive, id}) → section.panel
//   body / actions / foot 可以是节点、节点数组或返回它们的函数；span 追加 .span-N，flush → .is-flush。
// - stat({label, value, delta, deltaKind, hint, spark}) → div.stat，数值用 .stat-value.num（tabular-nums）。
// - kv(pairs) → dl.kv；pairs 为 [[label, value], ...] 或普通对象，value 可以是节点。
// - sectionTitle(text, {hint}) → 标题行（复用 .panel-title / .panel-sub）。

import { h } from "../dom.js";

/** 延迟求值：函数入参会被调用，其余原样返回。 */
function resolve(value, ...args) {
  return typeof value === "function" ? value(...args) : value;
}

/**
 * 面板容器。
 * @param {{title?: any, subtitle?: any, actions?: any, body?: any, foot?: any, className?: string,
 *          span?: number, flush?: boolean, interactive?: boolean, id?: string}} [options]
 * @returns {HTMLElement}
 */
export function panel({
  title,
  subtitle,
  actions,
  body,
  foot,
  className = "",
  span,
  flush = false,
  interactive = false,
  id,
} = {}) {
  const classes = ["panel"];
  if (span) classes.push(`span-${span}`);
  if (flush) classes.push("is-flush");
  if (interactive) classes.push("is-interactive");
  if (className) classes.push(className);

  const hasHead = title !== undefined && title !== null && title !== "" ? true : Boolean(subtitle) || Boolean(actions);
  const head = hasHead
    ? h(
        "div",
        { class: "panel-head" },
        h(
          "div",
          {},
          title ? h("div", { class: "panel-title" }, title) : null,
          subtitle ? h("div", { class: "panel-sub" }, subtitle) : null,
        ),
        actions ? h("div", { class: "panel-actions" }, resolve(actions)) : null,
      )
    : null;

  return h(
    "section",
    { class: classes, id },
    head,
    body === undefined || body === null ? null : h("div", { class: "panel-body" }, resolve(body)),
    foot ? h("div", { class: "panel-foot" }, resolve(foot)) : null,
  );
}

const DELTA_CLASSES = { up: "is-up", ok: "is-up", good: "is-up", down: "is-down", bad: "is-down" };

/**
 * 统计卡。
 * @param {{label?: any, value?: any, delta?: any, deltaKind?: string, hint?: any, spark?: Node}} [options]
 * @returns {HTMLElement}
 */
export function stat({ label, value, delta, deltaKind = "neutral", hint, spark } = {}) {
  return h(
    "div",
    { class: "stat" },
    label === undefined || label === null ? null : h("div", { class: "stat-label" }, label),
    h("div", { class: "stat-value num" }, value === undefined || value === null ? "—" : value),
    delta === undefined || delta === null
      ? null
      : h("div", { class: ["stat-delta", DELTA_CLASSES[deltaKind] || ""] }, delta),
    hint ? h("div", { class: "dim", style: { "font-size": "var(--text-xs)" } }, hint) : null,
    spark ? h("div", { class: "stat-spark" }, spark) : null,
  );
}

/**
 * 键值列表。
 * @param {Array<[any, any]> | Record<string, any>} pairs
 * @returns {HTMLElement}
 */
export function kv(pairs) {
  const entries = Array.isArray(pairs) ? pairs : Object.entries(pairs || {});
  const list = h("dl", { class: "kv" });
  entries.forEach((entry) => {
    if (entry === null || entry === undefined) return;
    const [key, value] = Array.isArray(entry) ? entry : [String(entry), ""];
    list.appendChild(h("dt", {}, key));
    list.appendChild(h("dd", {}, value === undefined || value === null ? "—" : value));
  });
  return list;
}

/**
 * 小节标题。
 * @param {any} text
 * @param {{hint?: any}} [options]
 * @returns {HTMLElement}
 */
export function sectionTitle(text, { hint } = {}) {
  return h(
    "div",
    { class: "row-tight" },
    h("div", { class: "panel-title" }, text),
    hint ? h("span", { class: "panel-sub" }, hint) : null,
  );
}
