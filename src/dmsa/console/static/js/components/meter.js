// 计量条：meter(value01, {kind, label, showValue})。
// 契约：value01 夹到 0..1 后写入 --value（百分比），驱动 .meter > i 的宽度；
// kind ∈ ok | warn | bad → .is-ok / .is-warn / .is-bad；
// 既没有 label 也不 showValue 时直接返回 .meter 本身（便于塞进表格单元格），
// 否则返回一个带标签行的包裹元素（内部仍然只有一根 .meter）。

import { h } from "../dom.js";

function clamp01(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  return Math.min(1, Math.max(0, n));
}

/**
 * @param {number} value01 0..1 的比例
 * @param {{kind?: string, label?: any, showValue?: boolean}} [options]
 * @returns {HTMLElement}
 */
export function meter(value01, { kind, label, showValue = false } = {}) {
  const ratio = clamp01(value01);
  const bar = h(
    "div",
    {
      class: ["meter", kind ? `is-${kind}` : ""],
      style: { "--value": `${(ratio * 100).toFixed(2)}%` },
      role: "progressbar",
      "aria-valuemin": "0",
      "aria-valuemax": "100",
      "aria-valuenow": String(Math.round(ratio * 100)),
      "aria-label": label === undefined || label === null ? null : String(label),
    },
    h("i"),
  );
  if (!label && !showValue) return bar;
  return h(
    "div",
    { style: { display: "flex", "flex-direction": "column", gap: "5px" } },
    h(
      "div",
      { class: "row-tight" },
      label ? h("span", { class: "dim" }, label) : null,
      showValue ? h("span", { class: "num push" }, `${(ratio * 100).toFixed(1)}%`) : null,
    ),
    bar,
  );
}
