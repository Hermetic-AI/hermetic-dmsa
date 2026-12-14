// 骨架屏：skeleton({rows, height, gap}) → 一组 .skeleton 条；skeletonPanel({rows}) → 整块 .panel 占位。
// 契约：纯展示，容器 aria-hidden，不拦截点击；行宽按固定序列变化，保证同参数下每次渲染形状一致。

import { h } from "../dom.js";

const WIDTHS = ["100%", "88%", "94%", "72%", "84%", "66%", "92%", "78%"];

/**
 * @param {{rows?: number, height?: number, gap?: number|string}} [options]
 * @returns {HTMLElement}
 */
export function skeleton({ rows = 3, height = 14, gap } = {}) {
  const count = Math.max(1, Math.min(24, Math.trunc(Number(rows) || 3)));
  const size = Number(height) > 0 ? Number(height) : 14;
  const spacing =
    gap === undefined || gap === null ? "var(--space-2)" : typeof gap === "number" ? `${gap}px` : String(gap);
  return h(
    "div",
    {
      "aria-hidden": "true",
      style: { display: "flex", "flex-direction": "column", gap: spacing },
    },
    Array.from({ length: count }, (_, index) =>
      h("div", {
        class: "skeleton",
        style: { height: `${size}px`, width: WIDTHS[index % WIDTHS.length] },
      }),
    ),
  );
}

/**
 * 视图加载期间的整块占位面板（router.js 使用）。
 * @param {{rows?: number}} [options]
 * @returns {HTMLElement}
 */
export function skeletonPanel({ rows = 4 } = {}) {
  return h(
    "section",
    { class: "panel span-12", "aria-busy": "true" },
    h("div", { class: "panel-head" }, h("div", { class: "skeleton", style: { width: "180px", height: "18px" } })),
    h("div", { class: "panel-body" }, skeleton({ rows })),
  );
}
