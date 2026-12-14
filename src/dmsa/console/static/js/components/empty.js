// 空状态：emptyState({title, hint, action}) → div.empty。
// 契约：title 缺省为「暂无数据」；hint 可选；action 为节点或节点数组（例如一个按钮）。
// 纯展示组件，任何图表 / 表格在数据为空时都复用它，保证空态观感一致。

import { h } from "../dom.js";

/**
 * @param {{title?: any, hint?: any, action?: Node | Node[]}} [options]
 * @returns {HTMLElement}
 */
export function emptyState({ title = "暂无数据", hint, action } = {}) {
  return h(
    "div",
    { class: "empty" },
    h("div", { class: "empty-title" }, title),
    hint ? h("div", { class: "empty-hint" }, hint) : null,
    action === undefined || action === null ? null : action,
  );
}
