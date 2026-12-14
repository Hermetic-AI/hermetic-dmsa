// 图表基础设施：比例尺、刻度、容器、提示框与配色。
// 契约：
// - 颜色一律通过 CSS 变量引用（var(--*)），seriesColor 永远返回变量引用，绝不返回硬编码色值；
//   只有 canvas 这类必须拿到真实色值的场合才用 resolveCssVar(name)（接受 "--x" 或 "var(--x)"）。
// - scaleLinear / niceTicks 对退化输入（单点、零跨度、NaN）保持有限输出，不产生 NaN。
// - 提示框是容器内的 .chart-tooltip，坐标为容器像素坐标；空数据统一用 emptyChart。

import { h, replace } from "../dom.js";
import { emptyState } from "../components/empty.js";

const SERIES = ["--accent", "--accent-2", "--ok", "--warn", "--info", "--bad"];

/**
 * 线性比例尺。
 * @param {[number, number]} domain
 * @param {[number, number]} range
 * @returns {((value: number) => number) & {invert: (value: number) => number, domain: number[], range: number[]}}
 */
export function scaleLinear([d0, d1], [r0, r1]) {
  const domain = [Number(d0), Number(d1)];
  const range = [Number(r0), Number(r1)];
  const span = domain[1] - domain[0];
  const k = span === 0 ? 0 : (range[1] - range[0]) / span;
  const scale = (value) => range[0] + (Number(value) - domain[0]) * k;
  scale.invert = (value) => (k === 0 ? domain[0] : domain[0] + (Number(value) - range[0]) / k);
  scale.domain = domain;
  scale.range = range;
  return scale;
}

function niceStep(raw) {
  if (!Number.isFinite(raw) || raw <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(raw));
  const error = raw / power;
  const multiple = error >= 7.5 ? 10 : error >= 3.5 ? 5 : error >= 1.5 ? 2 : 1;
  return multiple * power;
}

/**
 * 取整刻度（1 / 2 / 5 × 10^n）。
 * @param {number} min
 * @param {number} max
 * @param {number} [count]
 * @returns {number[]}
 */
export function niceTicks(min, max, count = 5) {
  let lo = Number(min);
  let hi = Number(max);
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [0, 1];
  if (lo === hi) {
    if (lo >= 0) hi = lo + 1;
    else lo = hi - 1;
  }
  if (lo > hi) [lo, hi] = [hi, lo];
  const step = niceStep((hi - lo) / Math.max(1, Number(count) || 5));
  const start = Math.floor(lo / step) * step;
  const end = Math.ceil(hi / step) * step;
  const ticks = [];
  for (let value = start; value <= end + step * 1e-9 && ticks.length < 64; value += step) {
    ticks.push(Number(value.toFixed(10)));
  }
  return ticks;
}

function legendNode(legend) {
  if (!legend) return null;
  if (legend instanceof Node) return legend;
  const items = Array.isArray(legend) ? legend : [legend];
  const nodes = items.filter(Boolean).map((item) =>
    h(
      "span",
      {},
      h("span", { class: "swatch", style: { background: item.color || seriesColor(0) } }),
      item.label === undefined || item.label === null ? "" : item.label,
    ),
  );
  return h("div", { class: "chart-legend" }, nodes);
}

/**
 * 图表容器（.chart）。
 * @param {{title?: any, legend?: any, height?: number, className?: string}} [options]
 * @returns {HTMLElement}
 */
export function chartContainer({ title, legend, height, className = "" } = {}) {
  const container = h("div", { class: ["chart", className] });
  if (title) container.appendChild(h("div", { class: "chart-title" }, title));
  const legendEl = legendNode(legend);
  if (legendEl) container.appendChild(legendEl);
  if (height) container.dataset.height = String(height);
  return container;
}

/**
 * 显示提示框。
 * @param {HTMLElement} container .chart 容器
 * @param {number} x 相对容器的像素坐标
 * @param {number} y 相对容器的像素坐标（提示框会向上偏移）
 * @param {{label?: any, value?: any}} [options]
 */
export function showTooltip(container, x, y, { label = "", value = "" } = {}) {
  if (!container) return;
  let tip = container.querySelector(".chart-tooltip");
  if (!tip) {
    tip = h("div", { class: "chart-tooltip", "aria-hidden": "true" });
    container.appendChild(tip);
  }
  replace(tip, label ? h("div", { class: "tt-label" }, label) : null, h("div", { class: "tt-value" }, String(value)));
  tip.style.left = `${Number(x) || 0}px`;
  tip.style.top = `${Number(y) || 0}px`;
  tip.classList.add("is-visible");
}

/**
 * 隐藏提示框。
 * @param {HTMLElement} container
 */
export function hideTooltip(container) {
  const tip = container?.querySelector?.(".chart-tooltip");
  if (tip) tip.classList.remove("is-visible");
}

/**
 * 读取根元素上的 CSS 变量真实值（canvas 用）。
 * @param {string} name 例如 "--accent" 或 "var(--accent)"
 * @returns {string}
 */
export function resolveCssVar(name) {
  const token = String(name ?? "").trim().replace(/^var\(/, "").replace(/\)$/, "");
  if (!token || typeof getComputedStyle !== "function" || typeof document === "undefined") return "";
  const key = token.startsWith("--") ? token : `--${token}`;
  const value = getComputedStyle(document.documentElement).getPropertyValue(key);
  return value ? value.trim() : "";
}

/**
 * 第 index 条序列的配色（CSS 变量引用，循环取用）。
 * @param {number} index
 * @returns {string}
 */
export function seriesColor(index) {
  const i = Math.abs(Math.trunc(Number(index) || 0)) % SERIES.length;
  return `var(${SERIES[i]})`;
}

/**
 * 空图表。
 * @param {string} [message]
 * @returns {HTMLElement}
 */
export function emptyChart(message = "暂无数据") {
  return h("div", { class: "chart" }, emptyState({ title: message }));
}
