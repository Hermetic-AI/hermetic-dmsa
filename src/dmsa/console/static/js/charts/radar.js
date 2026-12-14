// 雷达图：radarChart({axes, size})。
// 契约：axes = [{label, value, max}]，至少 3 个维度，否则返回 emptyChart；
// value 会被夹到 [0, max]；输出 .radar-ring / .radar-axis / .radar-area / .radar-point / .radar-label，
// 配色全部来自 charts.css 的 CSS 变量；size 是正方形边长（像素）。

import { svg } from "../dom.js";
import { chartContainer, emptyChart } from "./chart-core.js";

const RINGS = [0.25, 0.5, 0.75, 1];

function polar(cx, cy, radius, angle) {
  return [cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius];
}

/**
 * @param {{axes?: Array<{label?: any, value?: any, max?: any}>, size?: number}} [options]
 * @returns {HTMLElement}
 */
export function radarChart({ axes = [], size = 260 } = {}) {
  const list = (Array.isArray(axes) ? axes : []).filter((item) => item && item.label !== undefined);
  if (list.length < 3) return emptyChart("至少需要 3 个维度");

  const box = Math.max(160, Number(size) || 260);
  const center = box / 2;
  const radius = box / 2 - 34;
  const count = list.length;
  const angleOf = (index) => -Math.PI / 2 + (index / count) * Math.PI * 2;
  const point = (index, ratio) => polar(center, center, radius * ratio, angleOf(index));
  const polygon = (coords) => coords.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" ");

  const root = svg("svg", {
    viewBox: `0 0 ${box} ${box}`,
    preserveAspectRatio: "xMidYMid meet",
    role: "img",
    style: `width:${box}px;height:${box}px;max-width:100%;margin:0 auto`,
  });

  RINGS.forEach((ratio) => {
    root.appendChild(svg("polygon", { class: "radar-ring", points: polygon(list.map((_, index) => point(index, ratio))) }));
  });
  list.forEach((_, index) => {
    const [x, y] = point(index, 1);
    root.appendChild(svg("line", { class: "radar-axis", x1: center, y1: center, x2: x.toFixed(2), y2: y.toFixed(2) }));
  });

  const shape = list.map((axis, index) => {
    const max = Number(axis.max) > 0 ? Number(axis.max) : 1;
    const value = Math.min(max, Math.max(0, Number(axis.value) || 0));
    return point(index, value / max);
  });
  root.appendChild(svg("polygon", { class: "radar-area", points: polygon(shape) }));

  shape.forEach(([x, y], index) => {
    const axis = list[index];
    root.appendChild(
      svg(
        "circle",
        { class: "radar-point", cx: x.toFixed(2), cy: y.toFixed(2), r: 2.6 },
        svg("title", {}, `${axis.label}：${axis.value ?? "—"} / ${axis.max ?? 1}`),
      ),
    );
  });

  list.forEach((axis, index) => {
    const angle = angleOf(index);
    const [x, y] = polar(center, center, radius + 14, angle);
    const cos = Math.cos(angle);
    const anchor = cos > 0.25 ? "start" : cos < -0.25 ? "end" : "middle";
    root.appendChild(
      svg("text", { class: "radar-label", x: x.toFixed(2), y: (y + 3).toFixed(2), "text-anchor": anchor }, String(axis.label)),
    );
  });

  const container = chartContainer({ height: box });
  container.appendChild(root);
  return container;
}
