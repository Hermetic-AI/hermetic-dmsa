// 抽屉与对话框：openDrawer / closeDrawer / openDialog / closeDialog。
// 契约：
// - 复用 index.html 里的 #overlay / #drawer / #dialog，只切换 .is-open 与 aria-hidden。
// - body 可以是节点、节点数组或返回节点的函数；footer 可以是节点、节点数组，或接收 close 回调的函数。
// - 同一层重复打开只替换内容，不会叠出第二层（视图常见的「先骨架后详情」写法）。
// - ESC 与点击遮罩关闭最上层（对话框 z-index 高于抽屉，优先关对话框）；命令面板打开时 ESC 归它处理。
// - 关闭后把焦点还给打开前的元素；内容在退场动画结束后清空。

import { h, qs, replace } from "../dom.js";
import { icon } from "../icons.js";

/** 当前打开的层：kind → {el, restore}。 */
const layers = { drawer: null, dialog: null };
let wired = false;

function syncOverlay() {
  const overlay = qs("#overlay");
  if (!overlay) return;
  const open = Boolean(layers.drawer || layers.dialog);
  overlay.classList.toggle("is-open", open);
  overlay.setAttribute("aria-hidden", open ? "false" : "true");
}

function closeLayer(kind) {
  const entry = layers[kind];
  if (!entry) return;
  layers[kind] = null;
  entry.el.classList.remove("is-open");
  entry.el.setAttribute("aria-hidden", "true");
  syncOverlay();
  if (entry.restore && document.contains(entry.restore)) entry.restore.focus?.();
  // 退场动画结束后清空内容；如果期间又被重新打开则保留。
  window.setTimeout(() => {
    if (layers[kind]?.el !== entry.el) replace(entry.el);
  }, 450);
}

/** 关闭最上层：对话框优先，其次抽屉。 */
function closeTop() {
  if (layers.dialog) {
    closeLayer("dialog");
    return true;
  }
  if (layers.drawer) {
    closeLayer("drawer");
    return true;
  }
  return false;
}

function ensureWired() {
  if (wired) return;
  wired = true;
  qs("#overlay")?.addEventListener("click", () => closeTop());
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || (!layers.drawer && !layers.dialog)) return;
    if (qs("#palette")?.classList.contains("is-open")) return;
    event.preventDefault();
    closeTop();
  });
}

function resolve(value, close) {
  return typeof value === "function" ? value(close) : value;
}

function renderLayer(kind, el, options, close) {
  const head = h(
    "div",
    { class: `${kind}-head` },
    h(
      "div",
      {},
      h("div", { class: "panel-title" }, options.title === undefined || options.title === null ? "" : options.title),
      options.subtitle ? h("div", { class: "panel-sub" }, options.subtitle) : null,
    ),
    h(
      "button",
      { class: "btn btn-icon btn-ghost push", type: "button", "aria-label": "关闭", onclick: close },
      icon("x", { size: 16 }),
    ),
  );
  const body = h("div", { class: `${kind}-body` }, resolve(options.body, close));
  const foot = options.footer ? h("div", { class: `${kind}-foot` }, resolve(options.footer, close)) : null;
  replace(el, head, body, foot);
  el.style.width = !options.width ? '' : typeof options.width === "number" ? `${options.width}px` : String(options.width);
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "true");
  if (options.title) el.setAttribute("aria-label", String(options.title));
  return body;
}

function openLayer(kind, selector, options) {
  ensureWired();
  const el = qs(selector);
  if (!el) return;
  const entry = layers[kind] || { el, restore: document.activeElement };
  const close = () => closeLayer(kind);
  const body = renderLayer(kind, el, options, close);
  if (!layers[kind]) {
    layers[kind] = entry;
    el.classList.add("is-open");
    el.setAttribute("aria-hidden", "false");
    el.setAttribute("tabindex", "-1");
  }
  syncOverlay();
  const focusTarget = body.querySelector("input, textarea, select, button") || el;
  focusTarget.focus?.();
}

/**
 * 打开右侧抽屉。
 * @param {{title?: any, subtitle?: any, body?: any, footer?: any, width?: number|string}} [options]
 */
export function openDrawer(options = {}) {
  openLayer("drawer", "#drawer", options);
}

/** 关闭抽屉（未打开时为空操作）。 */
export function closeDrawer() {
  closeLayer("drawer");
}

/**
 * 打开居中对话框。
 * @param {{title?: any, body?: any, footer?: any}} [options]
 */
export function openDialog(options = {}) {
  openLayer("dialog", "#dialog", options);
}

/** 关闭对话框（未打开时为空操作）。 */
export function closeDialog() {
  closeLayer("dialog");
}
