// JSON 视图：jsonView(value, {maxHeight}) → pre.json，用 .k / .s / .n / .b / .null 着色。
// 契约：全部用 DOM 节点拼装，绝不用 innerHTML 承载数据；
// 循环引用渲染为 "[Circular]"，深度超过上限时截断为 "…"，任何异常都退化为纯文本而不抛出。

import { h } from "../dom.js";

const MAX_DEPTH = 24;
const INDENT = "  ";

const text = (value) => document.createTextNode(value);
const span = (className, value) => h("span", { class: className }, value);

function renderValue(value, depth, seen) {
  if (value === null || value === undefined) return [span("null", "null")];
  const type = typeof value;
  if (type === "string") return [span("s", JSON.stringify(value))];
  if (type === "number") return [span("n", Number.isFinite(value) ? String(value) : "null")];
  if (type === "boolean") return [span("b", String(value))];
  if (type === "bigint") return [span("n", `${value}n`)];
  if (type !== "object") return [span("null", "null")];
  if (value instanceof Date) return [span("s", JSON.stringify(value.toISOString()))];
  if (seen.has(value)) return [span("null", '"[Circular]"')];
  if (depth >= MAX_DEPTH) return [span("null", '"…"')];

  seen.add(value);
  const isArray = Array.isArray(value);
  const entries = isArray ? value.map((item, index) => [String(index), item]) : Object.entries(value);
  const inner = INDENT.repeat(depth + 1);
  const outer = INDENT.repeat(depth);
  const nodes = [text(isArray ? "[" : "{")];
  entries.forEach(([key, item], index) => {
    nodes.push(text(`\n${inner}`));
    if (!isArray) nodes.push(span("k", JSON.stringify(key)), text(": "));
    nodes.push(...renderValue(item, depth + 1, seen));
    if (index < entries.length - 1) nodes.push(text(","));
  });
  if (entries.length) nodes.push(text(`\n${outer}`));
  nodes.push(text(isArray ? "]" : "}"));
  seen.delete(value);
  return nodes;
}

/**
 * @param {any} value
 * @param {{maxHeight?: number|string}} [options]
 * @returns {HTMLElement}
 */
export function jsonView(value, { maxHeight } = {}) {
  const pre = h("pre", { class: "json" });
  if (maxHeight) pre.style.maxHeight = typeof maxHeight === "number" ? `${maxHeight}px` : String(maxHeight);
  try {
    for (const node of renderValue(value, 0, new WeakSet())) pre.appendChild(node);
  } catch {
    pre.textContent = String(value);
  }
  return pre;
}
