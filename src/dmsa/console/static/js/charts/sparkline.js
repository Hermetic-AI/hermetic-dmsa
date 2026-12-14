// 迷你趋势线：sparkline(values, {width, height, color, area}) → svg。
// 契约：
// - 0 个有效值时返回空 svg（不产生 NaN 路径）；1 个值时画一条中位水平线；非数字输入被丢弃。
// - 不传 color 时使用 .spark-line / .spark-area 的 CSS 变量配色；传 color（CSS 变量引用）时内联覆盖。
// - 纯展示，aria-hidden，不带坐标轴与提示框。

import { svg } from "../dom.js";

/**
 * @param {Array<number>} values
 * @param {{width?: number, height?: number, color?: string, area?: boolean}} [options]
 * @returns {SVGElement}
 */
export function sparkline(values, { width = 120, height = 34, color, area = true } = {}) {
  const w = Math.max(8, Number(width) || 120);
  const hgt = Math.max(8, Number(height) || 34);
  const root = svg("svg", {
    class: "sparkline",
    viewBox: `0 0 ${w} ${hgt}`,
    width: w,
    height: hgt,
    preserveAspectRatio: "none",
    role: "img",
    "aria-hidden": "true",
  });

  const points = (Array.isArray(values) ? values : []).map(Number).filter(Number.isFinite);
  if (!points.length) return root;

  let min = Infinity;
  let max = -Infinity;
  for (const value of points) {
    if (value < min) min = value;
    if (value > max) max = value;
  }
  const span = max - min;
  const pad = 2;
  const stepX = points.length > 1 ? (w - pad * 2) / (points.length - 1) : 0;
  const coords =
    points.length === 1
      ? [
          [pad, hgt / 2],
          [w - pad, hgt / 2],
        ]
      : points.map((value, index) => [
          pad + index * stepX,
          span === 0 ? hgt / 2 : hgt - pad - ((value - min) / span) * (hgt - pad * 2),
        ]);
  const line = coords
    .map(([x, y], index) => `${index === 0 ? "M" : "L"}${x.toFixed(2)} ${y.toFixed(2)}`)
    .join(" ");

  if (area) {
    const first = coords[0];
    const last = coords[coords.length - 1];
    root.appendChild(
      svg("path", {
        class: "spark-area",
        d: `${line} L${last[0].toFixed(2)} ${hgt} L${first[0].toFixed(2)} ${hgt} Z`,
        style: color ? `fill:color-mix(in oklch, ${color} 18%, transparent)` : null,
      }),
    );
  }
  root.appendChild(svg("path", { class: "spark-line", d: line, style: color ? `stroke:${color}` : null }));
  return root;
}
