// 力导向图：forceGraph({nodes, edges, height, onSelect, maxNodes})
//   → {element, destroy, resetView, focusNode, zoomIn, zoomOut, zoomBy}。
// 契约：
// - 用 <canvas> 渲染并按 devicePixelRatio 缩放；初始坐标由下标决定（无随机数，同输入同结果）；
//   模拟只有斥力 + 弹簧 + 向心力，alpha 衰减到阈值后停止 rAF，交互时再唤醒。
// - 视口：拖拽空白处平移，滚轮以光标为中心缩放（0.4x–4x 夹紧）；resetView() 复位平移与缩放，
//   focusNode(id) 把节点移到画布中心并放大后选中（触发 onSelect），zoomIn / zoomOut / zoomBy 围绕画布中心缩放。
// - 拖拽节点、悬停高亮邻接、点击回调 onSelect(node) 保持可用；ResizeObserver 跟随宽度，
//   MutationObserver 跟随 data-theme 重新读取 CSS 变量色值。
// - 节点上限 maxNodes、边上限 maxNodes * 6，悬空边与自环直接丢弃，永不抛错；
//   element 被放进外层 .force-graph 时不会重复加边框与提示，否则自补 .force-graph / .fg-hint。
// - destroy() 可重复调用；没有节点或拿不到 2D 上下文时返回同样的 API（方法都是空操作）。

import { h } from "../dom.js";
import { emptyState } from "../components/empty.js";
import { resolveCssVar, seriesColor } from "./chart-core.js";
import { createViewport } from "./force-graph-view.js";
import { buildGraph, labelThreshold, step } from "./force-graph-sim.js";

const ZOOM_STEP = 1.25;
const FOCUS_SCALE = 2;
const CLICK_SLOP = 4;
const HINT = "拖拽空白处平移 · 滚轮缩放 · 拖拽节点移动 · 悬停高亮邻居 · 点击节点查看详情";
const NOOP_API = {
  destroy() {},
  resetView() {},
  focusNode: () => false,
  zoomIn() {},
  zoomOut() {},
  zoomBy() {},
};

export function forceGraph({ nodes = [], edges = [], height = 520, onSelect, maxNodes = 300 } = {}) {
  const limit = Math.max(1, Math.trunc(Number(maxNodes) || 300));
  const boxHeight = Math.max(160, Number(height) || 520);
  const element = h("div", {
    style: { position: "relative", width: "100%", height: `${boxHeight}px` },
  });

  const { sim, links, index } = buildGraph({ nodes, edges, limit });
  if (!sim.length) {
    element.appendChild(emptyState({ title: "没有可展示的节点" }));
    return { element, ...NOOP_API };
  }
  const threshold = labelThreshold(sim);
  const view = createViewport();

  const kindColors = new Map();
  let palette = { edge: "", text: "", accent: "", font: "sans-serif" };
  function refreshColors() {
    Array.from(new Set(sim.map((node) => node.kind))).forEach((kind, i) => {
      kindColors.set(kind, resolveCssVar(seriesColor(i)));
    });
    palette = {
      edge: resolveCssVar("--border-strong"),
      text: resolveCssVar("--fg-muted"),
      accent: resolveCssVar("--accent"),
      font: resolveCssVar("--font-sans") || "sans-serif",
    };
  }

  const canvas = h("canvas", { style: { display: "block", width: "100%", height: "100%" } });
  element.appendChild(canvas);
  const ctx = canvas.getContext("2d");
  if (!ctx) return { element, ...NOOP_API };

  let width = 640;
  let alpha = 1;
  let raf = 0;
  let destroyed = false;
  let decorated = false;
  let dragging = null;
  let panning = null;
  let hovered = null;
  let selected = null;
  let startX = 0;
  let startY = 0;
  let moved = 0;

  function resize() {
    const rect = element.getBoundingClientRect();
    width = Math.max(240, Math.round(rect.width || element.clientWidth || 640));
    const dpr = Math.min(3, window.devicePixelRatio || 1);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(boxHeight * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    view.setSize(width, boxHeight);
    schedule();
  }

  function decorate() {
    if (decorated) return;
    decorated = true;
    if (element.parentElement?.classList.contains("force-graph")) return;
    element.classList.add("force-graph");
    element.appendChild(h("div", { class: "fg-hint" }, HINT));
  }

  function draw() {
    const active = hovered || selected;
    ctx.clearRect(0, 0, width, boxHeight);
    ctx.lineWidth = 1;
    ctx.strokeStyle = palette.edge;
    for (const link of links) {
      const dim = active && link.source !== active && link.target !== active;
      ctx.globalAlpha = dim ? 0.12 : Math.min(0.9, 0.25 + link.weight * 0.1);
      const [x1, y1] = view.toScreen(link.source.x, link.source.y);
      const [x2, y2] = view.toScreen(link.target.x, link.target.y);
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
    }
    ctx.font = `500 11px ${palette.font}`;
    ctx.textBaseline = "middle";
    for (const node of sim) {
      const [x, y] = view.toScreen(node.x, node.y);
      const radius = node.r * view.scale;
      const dim = active && node !== active && !active.links.has(node);
      ctx.globalAlpha = dim ? 0.22 : 1;
      ctx.fillStyle = kindColors.get(node.kind) || palette.accent;
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fill();
      if (node === active) {
        ctx.lineWidth = 2;
        ctx.strokeStyle = palette.text;
        ctx.stroke();
        ctx.lineWidth = 1;
      }
      const showLabel = node === active || (!active && node.degree >= threshold);
      if (showLabel) {
        ctx.fillStyle = palette.text;
        ctx.fillText(String(node.data.label ?? node.id).slice(0, 28), x + radius + 4, y);
      }
    }
    ctx.globalAlpha = 1;
  }

  function nodeAt(px, py) {
    let best = null;
    let bestDist = Infinity;
    for (const node of sim) {
      const [x, y] = view.toScreen(node.x, node.y);
      const dist = Math.hypot(x - px, y - py);
      if (dist <= node.r * view.scale + 5 && dist < bestDist) {
        best = node;
        bestDist = dist;
      }
    }
    return best;
  }

  function localPoint(event) {
    const rect = canvas.getBoundingClientRect();
    return [event.clientX - rect.left, event.clientY - rect.top];
  }

  function onDown(event) {
    const [px, py] = localPoint(event);
    startX = px;
    startY = py;
    moved = 0;
    dragging = nodeAt(px, py);
    if (dragging) {
      dragging.fx = dragging.x;
      dragging.fy = dragging.y;
    } else {
      panning = { x: px, y: py };
    }
    canvas.setPointerCapture?.(event.pointerId);
  }

  function onMove(event) {
    const [px, py] = localPoint(event);
    moved = Math.max(moved, Math.hypot(px - startX, py - startY));
    if (dragging) {
      const [wx, wy] = view.toWorld(px, py);
      dragging.fx = wx;
      dragging.fy = wy;
      alpha = Math.max(alpha, 0.3);
      schedule();
      return;
    }
    if (panning) {
      view.pan(px - panning.x, py - panning.y);
      panning = { x: px, y: py };
      schedule();
      return;
    }
    const node = nodeAt(px, py);
    if (node !== hovered) {
      hovered = node;
      canvas.style.cursor = node ? "pointer" : "grab";
      schedule();
    }
  }

  function onUp(event) {
    const node = dragging;
    const wasPanning = Boolean(panning);
    if (!node && !wasPanning) return;
    dragging = null;
    panning = null;
    canvas.releasePointerCapture?.(event.pointerId);
    if (node) {
      node.fx = null;
      node.fy = null;
      alpha = Math.max(alpha, 0.15);
      if (moved < CLICK_SLOP) {
        selected = node;
        if (typeof onSelect === "function") onSelect(node.data);
      }
    }
    schedule();
  }

  function onLeave() {
    if (dragging || panning || !hovered) return;
    hovered = null;
    schedule();
  }

  function onWheel(event) {
    if (destroyed) return;
    event.preventDefault?.();
    const [px, py] = localPoint(event);
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? boxHeight : 1;
    view.zoomAt(px, py, Math.exp(-(Number(event.deltaY) || 0) * unit * 0.0015));
    schedule();
  }

  function frame() {
    raf = 0;
    if (destroyed) return;
    decorate();
    if (alpha > 0.01) alpha = step(sim, links, alpha);
    draw();
    if (alpha > 0.01 || dragging || panning) schedule();
  }

  function schedule() {
    if (destroyed || raf) return;
    raf = window.requestAnimationFrame(frame);
  }

  function resetView() {
    if (destroyed) return;
    view.reset();
    schedule();
  }

  function focusNode(id) {
    if (destroyed) return false;
    const node = index.get(String(id));
    if (!node) return false;
    view.centerOn(node.x, node.y, Math.max(view.scale, FOCUS_SCALE));
    selected = node;
    hovered = null;
    if (typeof onSelect === "function") onSelect(node.data);
    schedule();
    return true;
  }

  function zoomBy(factor) {
    if (destroyed) return;
    view.zoomBy(factor);
    schedule();
  }

  const resizeObserver = new ResizeObserver(() => resize());
  resizeObserver.observe(element);
  const themeObserver = new MutationObserver(() => {
    refreshColors();
    schedule();
  });
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  canvas.addEventListener("pointerdown", onDown);
  canvas.addEventListener("pointermove", onMove);
  canvas.addEventListener("pointerup", onUp);
  canvas.addEventListener("pointercancel", onUp);
  canvas.addEventListener("pointerleave", onLeave);
  canvas.addEventListener("wheel", onWheel, { passive: false });

  refreshColors();
  resize();

  function destroy() {
    if (destroyed) return;
    destroyed = true;
    if (raf) window.cancelAnimationFrame(raf);
    raf = 0;
    resizeObserver.disconnect();
    themeObserver.disconnect();
    canvas.removeEventListener("pointerdown", onDown);
    canvas.removeEventListener("pointermove", onMove);
    canvas.removeEventListener("pointerup", onUp);
    canvas.removeEventListener("pointercancel", onUp);
    canvas.removeEventListener("pointerleave", onLeave);
    canvas.removeEventListener("wheel", onWheel);
  }

  return {
    element,
    destroy,
    resetView,
    focusNode,
    zoomIn: () => zoomBy(ZOOM_STEP),
    zoomOut: () => zoomBy(1 / ZOOM_STEP),
    zoomBy,
  };
}
