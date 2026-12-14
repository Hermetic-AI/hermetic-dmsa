// 热力图：heatmap({rows, cols, values, format, colorVar})。
// 契约：
// - values 为 [rowIndex][colIndex] 二维数组，缺失或非数字的单元格按 0 强度渲染；
// - 每个单元格把归一化强度写进 --heat（0..100）并同步到 data-heat，供 CSS 的 color-mix 使用；
// - 上限 40 行 × 20 列，超出部分截断并在根节点标记 data-truncated="true"；
// - 行名用 .heatmap-label，列名用 .heatmap-head；空输入返回 emptyChart。

import { h } from "../dom.js";
import { num } from "../format.js";
import { emptyChart } from "./chart-core.js";

const MAX_ROWS = 40;
const MAX_COLS = 20;

/**
 * @param {{rows?: Array<any>, cols?: Array<any>, values?: Array<Array<any>>, format?: (value: any) => string,
 *          colorVar?: string}} [options]
 * @returns {HTMLElement}
 */
export function heatmap({ rows = [], cols = [], values = [], format, colorVar = "var(--accent)" } = {}) {
  const allRows = Array.isArray(rows) ? rows : [];
  const allCols = Array.isArray(cols) ? cols : [];
  const rowLabels = allRows.slice(0, MAX_ROWS);
  const colLabels = allCols.slice(0, MAX_COLS);
  if (!rowLabels.length || !colLabels.length) return emptyChart("暂无数据");

  const matrix = Array.isArray(values) ? values : [];
  const fmt =
    typeof format === "function"
      ? (value) => String(format(value))
      : (value) => (value === null || value === undefined ? "—" : num(value));

  let min = Infinity;
  let max = -Infinity;
  rowLabels.forEach((_, r) => {
    colLabels.forEach((__, c) => {
      const n = Number(matrix[r]?.[c]);
      if (Number.isFinite(n)) {
        if (n < min) min = n;
        if (n > max) max = n;
      }
    });
  });
  const span = max - min;
  const heatOf = (raw) => {
    const n = Number(raw);
    if (!Number.isFinite(n)) return 0;
    if (span === 0) return n === 0 ? 0 : 100;
    return Math.round(((n - min) / span) * 100);
  };

  const grid = h("div", { class: "heatmap" });
  grid.style.gridTemplateColumns = `minmax(96px, auto) repeat(${colLabels.length}, minmax(26px, 1fr))`;
  if (rowLabels.length < allRows.length || colLabels.length < allCols.length) grid.dataset.truncated = "true";

  grid.appendChild(h("div", { class: "heatmap-head" }));
  colLabels.forEach((col) => {
    grid.appendChild(h("div", { class: "heatmap-head", title: String(col ?? "") }, String(col ?? "")));
  });

  rowLabels.forEach((row, r) => {
    grid.appendChild(h("div", { class: "heatmap-label", title: String(row ?? "") }, String(row ?? "")));
    colLabels.forEach((col, c) => {
      const raw = matrix[r]?.[c];
      const text = fmt(raw);
      const heat = heatOf(raw);
      const cell = h("div", { class: "heatmap-cell", title: `${row} · ${col}：${text}` }, text);
      cell.style.setProperty("--heat", String(heat));
      cell.dataset.heat = String(heat);
      if (colorVar && colorVar !== "var(--accent)") {
        cell.style.background = `color-mix(in oklch, ${colorVar} calc(var(--heat) * 1%), transparent)`;
      }
      grid.appendChild(cell);
    });
  });

  return grid;
}
