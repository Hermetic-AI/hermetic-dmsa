// 时间线图：timelineChart({points, height, format})。
// 契约：
// - points = [{t, value, label?}]，t 为 unix 秒、毫秒或 ISO 字符串；无效点被丢弃，并按时间升序排列；
// - 输出 .chart.timeline，内含 .tl-area / .tl-line / .tl-dot / .tl-label 与 x 时间轴；
// - y 轴刻度用 niceTicks，数值标签与提示框用 format（缺省 num）；空数据返回 emptyChart。

import { svg } from "../dom.js";
import { num } from "../format.js";
import { chartContainer, emptyChart, hideTooltip, niceTicks, scaleLinear, showTooltip } from "./chart-core.js";

function toMs(value) {
  if (value instanceof Date) return value.getTime();
  if (typeof value === "number") return Number.isFinite(value) ? (value > 1e12 ? value : value * 1000) : NaN;
  const parsed = Date.parse(String(value ?? ""));
  return Number.isNaN(parsed) ? NaN : parsed;
}

const pad2 = (n) => String(n).padStart(2, "0");

function timeLabel(ms, span) {
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return "";
  const clock = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  if (span <= 36 * 3600 * 1000) return clock;
  if (span <= 40 * 86400 * 1000) return `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${clock}`;
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

/**
 * @param {{points?: Array<{t?: any, value?: any, label?: any}>, height?: number, format?: (value: number) => string}} [options]
 * @returns {HTMLElement}
 */
export function timelineChart({ points = [], height = 200, format } = {}) {
  const rows = (Array.isArray(points) ? points : [])
    .map((item) => ({ t: toMs(item?.t), value: Number(item?.value), label: item?.label }))
    .filter((item) => Number.isFinite(item.t) && Number.isFinite(item.value))
    .sort((a, b) => a.t - b.t);
  if (!rows.length) return emptyChart("暂无数据");

  const fmt = typeof format === "function" ? (value) => String(format(value)) : (value) => num(value);
  const container = chartContainer({ height, className: "timeline" });
  const box = Math.max(120, Number(height) || 200);
  const width = Math.max(320, Math.round(box * 3));
  const margin = { top: 14, right: 14, bottom: 26, left: 46 };
  const plotW = width - margin.left - margin.right;
  const plotH = box - margin.top - margin.bottom;

  const tMin = rows[0].t;
  const tMax = rows[rows.length - 1].t;
  const tSpan = tMax - tMin;
  const x = scaleLinear(tSpan ? [tMin, tMax] : [tMin - 1, tMax + 1], [margin.left, margin.left + plotW]);
  const ticks = niceTicks(Math.min(0, ...rows.map((row) => row.value)), Math.max(...rows.map((row) => row.value)), 4);
  const y = scaleLinear([ticks[0], ticks[ticks.length - 1]], [margin.top + plotH, margin.top]);

  const root = svg("svg", {
    viewBox: `0 0 ${width} ${box}`,
    preserveAspectRatio: "xMidYMid meet",
    role: "img",
    style: `height:${box}px`,
  });
  const grid = svg("g", { class: "grid" });
  const axis = svg("g", { class: "axis" });
  ticks.forEach((tick) => {
    const yPos = y(tick);
    grid.appendChild(svg("line", { x1: margin.left, x2: margin.left + plotW, y1: yPos.toFixed(2), y2: yPos.toFixed(2) }));
    axis.appendChild(svg("text", { class: "tl-label", x: margin.left - 6, y: (yPos + 3).toFixed(2), "text-anchor": "end" }, fmt(tick)));
  });
  const tickCount = Math.min(rows.length, Math.max(2, Math.floor(plotW / 110)));
  for (let i = 0; i < tickCount; i += 1) {
    const t = tMin + (tSpan * i) / Math.max(1, tickCount - 1);
    const anchor = i === 0 ? "start" : i === tickCount - 1 ? "end" : "middle";
    axis.appendChild(
      svg("text", { class: "tl-label", x: x(t).toFixed(2), y: box - 8, "text-anchor": anchor }, timeLabel(t, tSpan)),
    );
  }
  root.append(grid, axis);

  const coords = rows.map((row) => [x(row.t), y(row.value)]);
  const line = coords.map(([px, py], index) => `${index === 0 ? "M" : "L"}${px.toFixed(2)} ${py.toFixed(2)}`).join(" ");
  const baseY = y(ticks[0]).toFixed(2);
  root.appendChild(
    svg("path", {
      class: "tl-area",
      d: `${line} L${coords[coords.length - 1][0].toFixed(2)} ${baseY} L${coords[0][0].toFixed(2)} ${baseY} Z`,
    }),
  );
  root.appendChild(svg("path", { class: "tl-line", d: line, fill: "none" }));

  rows.forEach((row, index) => {
    const [px, py] = coords[index];
    const dot = svg("circle", { class: "tl-dot", cx: px.toFixed(2), cy: py.toFixed(2), r: rows.length > 60 ? 2 : 3.2 });
    const label = row.label === undefined || row.label === null || row.label === "" ? timeLabel(row.t, tSpan) : String(row.label);
    dot.addEventListener("mouseenter", () => {
      const box2 = container.getBoundingClientRect();
      const rect = dot.getBoundingClientRect();
      showTooltip(container, rect.left - box2.left + rect.width / 2, rect.top - box2.top, { label, value: fmt(row.value) });
    });
    dot.addEventListener("mouseleave", () => hideTooltip(container));
    root.appendChild(dot);
  });

  container.appendChild(root);
  return container;
}
