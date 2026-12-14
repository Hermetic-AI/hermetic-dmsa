// 柱状图：barChart({data, height, horizontal, format, color, maxBars})。
// 契约：
// - data = [{label, value, color?}]，不做任何排序（顺序由调用方决定），非数字 value 被丢弃；
// - 超出 maxBars 的部分被截断，并在容器上标记 data-truncated="true"；
// - 竖向 / 横向两种布局都输出 .axis + .grid、数值标签与悬停提示；空数据返回 emptyChart；
// - 颜色默认走 seriesColor(0)（CSS 变量引用），可用 color 或单项 color 覆盖。

import { svg } from "../dom.js";
import { num } from "../format.js";
import {
  chartContainer,
  emptyChart,
  hideTooltip,
  niceTicks,
  scaleLinear,
  seriesColor,
  showTooltip,
} from "./chart-core.js";

const VALUE_STYLE = "fill:var(--fg-muted);font-size:10.5px";

function short(text, max) {
  const value = String(text ?? "");
  return value.length <= max ? value : `${value.slice(0, max - 1)}…`;
}

function bindTip(node, container, label, value) {
  node.addEventListener("mouseenter", () => {
    const box = container.getBoundingClientRect();
    const rect = node.getBoundingClientRect();
    showTooltip(container, rect.left - box.left + rect.width / 2, rect.top - box.top, { label, value });
  });
  node.addEventListener("mouseleave", () => hideTooltip(container));
}

/** 竖向柱：x 轴是类别，y 轴是数值。 */
function drawVertical(root, container, rows, { width, height, fmt, fill }) {
  const margin = { top: 18, right: 12, bottom: 26, left: 46 };
  const plotW = width - margin.left - margin.right;
  const plotH = height - margin.top - margin.bottom;
  const top = niceTicks(0, Math.max(0, ...rows.map((item) => Number(item.value))), 4);
  const ceiling = top[top.length - 1] || 1;
  const y = scaleLinear([0, ceiling], [margin.top + plotH, margin.top]);
  const grid = svg("g", { class: "grid" });
  const axis = svg("g", { class: "axis" });
  top.forEach((tick) => {
    const yPos = y(tick);
    grid.appendChild(svg("line", { x1: margin.left, x2: margin.left + plotW, y1: yPos, y2: yPos }));
    axis.appendChild(svg("text", { x: margin.left - 6, y: yPos + 3, "text-anchor": "end" }, fmt(tick)));
  });
  const stride = Math.max(1, Math.ceil(rows.length / Math.max(2, Math.floor(plotW / 70))));
  const step = plotW / rows.length;
  const barW = Math.max(4, Math.min(46, step * 0.62));
  rows.forEach((item, index) => {
    const value = Number(item.value);
    const x = margin.left + step * index + (step - barW) / 2;
    const yPos = y(value);
    const rect = svg("rect", {
      class: "bar-rect",
      x: x.toFixed(2),
      y: yPos.toFixed(2),
      width: barW.toFixed(2),
      height: Math.max(0, margin.top + plotH - yPos).toFixed(2),
      rx: 3,
      style: `fill:${fill(item)}`,
    });
    bindTip(rect, container, String(item.label ?? ""), fmt(value));
    root.appendChild(rect);
    root.appendChild(
      svg(
        "text",
        {
          x: (x + barW / 2).toFixed(2),
          y: Math.max(10, yPos - 5).toFixed(2),
          "text-anchor": "middle",
          style: VALUE_STYLE,
        },
        fmt(value),
      ),
    );
    if (index % stride === 0) {
      axis.appendChild(
        svg("text", { x: (x + barW / 2).toFixed(2), y: height - 8, "text-anchor": "middle" }, short(item.label, 14)),
      );
    }
  });
  root.insertBefore(grid, root.firstChild);
  root.insertBefore(axis, root.firstChild);
}

/** 横向柱：y 轴是类别，x 轴是数值。 */
function drawHorizontal(root, container, rows, { width, height, fmt, fill }) {
  const margin = { top: 10, right: 56, bottom: 24, left: 120 };
  const plotW = width - margin.left - margin.right;
  const plotH = height - margin.top - margin.bottom;
  const top = niceTicks(0, Math.max(0, ...rows.map((item) => Number(item.value))), 4);
  const ceiling = top[top.length - 1] || 1;
  const x = scaleLinear([0, ceiling], [margin.left, margin.left + plotW]);
  const grid = svg("g", { class: "grid" });
  const axis = svg("g", { class: "axis" });
  top.forEach((tick) => {
    const xPos = x(tick);
    grid.appendChild(svg("line", { x1: xPos, x2: xPos, y1: margin.top, y2: margin.top + plotH }));
    axis.appendChild(svg("text", { x: xPos, y: height - 8, "text-anchor": "middle" }, fmt(tick)));
  });
  const step = plotH / rows.length;
  const barH = Math.max(4, Math.min(24, step * 0.62));
  rows.forEach((item, index) => {
    const value = Number(item.value);
    const yPos = margin.top + step * index + (step - barH) / 2;
    const barW = Math.max(0, x(value) - margin.left);
    const rect = svg("rect", {
      class: "bar-rect",
      x: margin.left,
      y: yPos.toFixed(2),
      width: barW.toFixed(2),
      height: barH.toFixed(2),
      rx: 3,
      style: `fill:${fill(item)}`,
    });
    bindTip(rect, container, String(item.label ?? ""), fmt(value));
    root.appendChild(rect);
    root.appendChild(
      svg("text", { x: (margin.left + barW + 6).toFixed(2), y: (yPos + barH / 2 + 3).toFixed(2), style: VALUE_STYLE }, fmt(value)),
    );
    axis.appendChild(
      svg("text", { x: margin.left - 6, y: (yPos + barH / 2 + 3).toFixed(2), "text-anchor": "end" }, short(item.label, 18)),
    );
  });
  root.insertBefore(grid, root.firstChild);
  root.insertBefore(axis, root.firstChild);
}

/**
 * @param {{data?: Array<{label?: any, value?: any, color?: string}>, height?: number, horizontal?: boolean,
 *          format?: (value: number) => string, color?: string, maxBars?: number}} [options]
 * @returns {HTMLElement}
 */
export function barChart({ data = [], height = 220, horizontal = false, format, color, maxBars = 40 } = {}) {
  const all = (Array.isArray(data) ? data : []).filter(
    (item) => item && Number.isFinite(Number(item.value)),
  );
  if (!all.length) return emptyChart("暂无数据");

  const limit = Math.max(1, Math.trunc(Number(maxBars) || 40));
  const rows = all.slice(0, limit);
  const container = chartContainer({ height });
  if (rows.length < all.length) container.dataset.truncated = "true";

  const fmt = typeof format === "function" ? (value) => String(format(value)) : (value) => num(value);
  const fill = (item) => item.color || color || seriesColor(0);
  const box = Math.max(120, Number(height) || 220);
  const width = Math.max(320, Math.round(box * 3));
  const root = svg("svg", {
    viewBox: `0 0 ${width} ${box}`,
    preserveAspectRatio: "xMidYMid meet",
    role: "img",
    style: `height:${box}px`,
  });
  const context = { width, height: box, fmt, fill };
  if (horizontal) drawHorizontal(root, container, rows, context);
  else drawVertical(root, container, rows, context);
  container.appendChild(root);
  return container;
}
