// 分段切换：tabs({items, active, onChange}) → div.tabs > button.tab(.is-active)。
// 契约：items = [{id, label, count}]；组件不持有状态，点击只回调 onChange(id)，由调用方重绘；
// count 可选，存在时以弱化色显示在标签右侧。

import { h } from "../dom.js";

/**
 * @param {{items?: Array<{id: any, label?: any, count?: any}>, active?: any, onChange?: (id: any) => void}} [options]
 * @returns {HTMLElement}
 */
export function tabs({ items = [], active, onChange } = {}) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  return h(
    "div",
    { class: "tabs", role: "tablist" },
    list.map((item) => {
      const selected = item.id === active;
      const hasCount = item.count !== undefined && item.count !== null && item.count !== "";
      return h(
        "button",
        {
          class: ["tab", selected ? "is-active" : ""],
          type: "button",
          role: "tab",
          "aria-selected": selected ? "true" : "false",
          onclick: () => {
            if (typeof onChange === "function") onChange(item.id);
          },
        },
        h("span", {}, item.label === undefined || item.label === null ? String(item.id ?? "") : item.label),
        hasCount ? h("span", { class: "dim", style: { "margin-left": "6px" } }, String(item.count)) : null,
      );
    }),
  );
}
