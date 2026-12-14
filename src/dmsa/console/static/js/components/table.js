// 数据表格：dataTable({columns, rows, empty, onRowClick, dense, sortKey, sortDir, onSort, maxHeight, rowKey, selectedKey})。
// 契约：渲染 .table-wrap > table.table（表头 sticky）；
// - columns = [{key, label, align, width, sortable, className, render(row)}]，align:"right" 加 .col-num，
//   className 同时作用于 th 与 td；缺 render 时回退到 row[key]，render 抛错或单元格为空都不会让整张表炸掉。
// - 行可点击：tr.is-clickable → onRowClick(row)；selectedKey === rowKey(row, index) 时加 .is-selected。
// - 排序由调用方负责：这里只在可排序表头被点击时调用 onSort(key)，并用箭头与 aria-sort 标出当前方向。
// - rows 为空时在表体里渲染 empty 节点（缺省给一个空状态）。

import { h, append } from "../dom.js";
import { emptyState } from "./empty.js";

function resolveRowKey(rowKey) {
  if (typeof rowKey === "function") return rowKey;
  if (typeof rowKey === "string") return (row) => (row ? row[rowKey] : undefined);
  return (row, index) => (row && row.id !== undefined ? row.id : index);
}

function headerCell(column, sortKey, sortDir, onSort) {
  const sortable = Boolean(column.sortable) && typeof onSort === "function";
  const active = sortable && sortKey === column.key;
  const arrow = active ? (sortDir === "desc" ? "↓" : "↑") : "";
  return h(
    "th",
    {
      class: [column.align === "right" ? "col-num" : "", column.className || "", sortable ? "is-sortable" : ""],
      style: column.width ? { width: typeof column.width === "number" ? `${column.width}px` : String(column.width) } : null,
      "aria-sort": active ? (sortDir === "desc" ? "descending" : "ascending") : null,
      onclick: sortable ? () => onSort(column.key) : null,
    },
    column.label === undefined || column.label === null ? "" : column.label,
    arrow ? h("span", { class: "dim", style: { "margin-left": "4px" } }, arrow) : null,
  );
}

function bodyCell(column, row) {
  const td = h("td", { class: [column.align === "right" ? "col-num" : "", column.className || ""] });
  const hasRender = typeof column.render === "function";
  let value;
  if (hasRender) {
    try {
      value = column.render(row);
    } catch {
      value = null; // 单个单元格渲染失败不影响整表
    }
  } else {
    value = row ? row[column.key] : undefined;
  }
  if (value === null || value === undefined) {
    if (!hasRender) td.appendChild(h("span", { class: "dim" }, "—"));
  } else {
    append(td, [value]);
  }
  return td;
}

/**
 * @param {{columns?: Array<any>, rows?: Array<any>, empty?: Node, onRowClick?: (row: any) => void, dense?: boolean,
 *          sortKey?: string, sortDir?: string, onSort?: (key: string) => void, maxHeight?: number|string,
 *          rowKey?: ((row: any, index: number) => any) | string, selectedKey?: any}} [options]
 * @returns {HTMLElement}
 */
export function dataTable({
  columns = [],
  rows = [],
  empty,
  onRowClick,
  dense = false,
  sortKey,
  sortDir = "asc",
  onSort,
  maxHeight,
  rowKey,
  selectedKey,
} = {}) {
  const cols = Array.isArray(columns) ? columns.filter(Boolean) : [];
  const list = Array.isArray(rows) ? rows : [];
  const keyOf = resolveRowKey(rowKey);
  const clickable = typeof onRowClick === "function";
  const hasSelection = selectedKey !== undefined && selectedKey !== null;

  const wrap = h("div", { class: "table-wrap" });
  if (maxHeight) wrap.style.maxHeight = typeof maxHeight === "number" ? `${maxHeight}px` : String(maxHeight);

  const table = h("table", { class: ["table", dense ? "is-dense" : ""] });
  table.appendChild(
    h("thead", {}, h("tr", {}, cols.map((column) => headerCell(column, sortKey, sortDir, onSort)))),
  );

  const body = h("tbody");
  if (!list.length) {
    body.appendChild(
      h(
        "tr",
        {},
        h("td", { colspan: String(Math.max(1, cols.length)) }, empty || emptyState({ title: "暂无数据" })),
      ),
    );
  } else {
    list.forEach((row, index) => {
      const selected = hasSelection && keyOf(row, index) === selectedKey;
      const tr = h("tr", { class: [clickable ? "is-clickable" : "", selected ? "is-selected" : ""] });
      cols.forEach((column) => tr.appendChild(bodyCell(column, row)));
      if (clickable) tr.addEventListener("click", () => onRowClick(row));
      body.appendChild(tr);
    });
  }
  table.appendChild(body);
  wrap.appendChild(table);
  return wrap;
}
