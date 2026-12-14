// 节点搜索框：按 label / id 过滤当前子图节点，点击结果或回车调用 onPick。
// 契约：纯展示 + 回调，不发请求、不持有图实例；节点集合由调用方给定（当前子图的 nodes），
// onPick(node) 收到原始节点数据；结果最多 maxResults 条，多出的只提示数量；空关键字不渲染结果。

import { h, replace } from "../dom.js";
import { truncate } from "../format.js";

const DEFAULT_RESULTS = 8;

function matches(node, needle) {
  return String(node.label ?? "").toLowerCase().includes(needle) || String(node.id ?? "").toLowerCase().includes(needle);
}

/**
 * @param {{nodes?: Array<any>, onPick?: (node: any) => void, maxResults?: number, id?: string}} [options]
 * @returns {HTMLElement} .field（标签 + 输入框 + 结果列表）
 */
export function nodeSearch({ nodes = [], onPick, maxResults = DEFAULT_RESULTS, id = "g-node-search" } = {}) {
  const source = (Array.isArray(nodes) ? nodes : []).filter((node) => node && node.id !== undefined && node.id !== null);
  const limit = Math.max(1, Math.trunc(Number(maxResults) || DEFAULT_RESULTS));
  const results = h("div", { class: "tag-list" });
  let head = null;

  const pick = (node) => {
    if (node && typeof onPick === "function") onPick(node);
  };

  const draw = () => {
    const needle = input.value.trim().toLowerCase();
    head = null;
    if (!needle) {
      replace(results);
      return;
    }
    const found = source.filter((node) => matches(node, needle));
    head = found[0] || null;
    replace(
      results,
      found.slice(0, limit).map((node) =>
        h(
          "button",
          { class: "btn btn-sm", type: "button", title: String(node.id), onclick: () => pick(node) },
          truncate(node.label ?? node.id, 28),
          h("span", { class: "dim" }, ` · ${truncate(node.id, 24)}`),
        ),
      ),
      found.length > limit ? h("span", { class: "dim" }, `还有 ${found.length - limit} 个匹配`) : null,
      found.length ? null : h("span", { class: "dim" }, "没有匹配的节点"),
    );
  };

  const input = h("input", {
    class: "input",
    id,
    type: "search",
    value: "",
    placeholder: "按标签或 ID 搜索节点",
    autocomplete: "off",
    oninput: () => draw(),
    onkeydown: (event) => {
      if (event.key === "Enter") {
        event.preventDefault?.();
        pick(head);
      } else if (event.key === "Escape") {
        input.value = "";
        draw();
      }
    },
  });

  return h("div", { class: "field" }, h("label", { class: "field-label", for: id }, "节点搜索"), input, results);
}
