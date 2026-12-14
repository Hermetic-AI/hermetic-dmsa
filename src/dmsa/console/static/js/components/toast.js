// 轻提示：toast(message, {kind, timeout, action})。
// 契约：往 #toasts 追加 .toast.toast-<kind>；timeout > 0 时自动消失，
// 消失前先加 .is-out 播放退场动画再移除节点；点击整条提示可手动关闭；
// action = {label, run} 会渲染一个按钮，点击后执行 run 并关闭提示；返回 dismiss 函数。
// 宿主不存在时返回空函数，绝不抛错。

import { h, qs } from "../dom.js";

const OUT_MS = 260;

/**
 * @param {any} message 文本或节点
 * @param {{kind?: "info"|"ok"|"warn"|"bad", timeout?: number, action?: {label?: string, run: () => void}}} [options]
 * @returns {() => void} dismiss
 */
export function toast(message, { kind = "info", timeout = 4200, action } = {}) {
  const host = qs("#toasts");
  if (!host) return () => {};
  let timer = null;
  let gone = false;
  const dismiss = () => {
    if (gone) return;
    gone = true;
    if (timer) window.clearTimeout(timer);
    node.classList.add("is-out");
    window.setTimeout(() => node.remove(), OUT_MS);
  };
  const node = h(
    "div",
    { class: `toast toast-${kind}`, role: "status" },
    h("div", { style: { flex: "1", "min-width": "0" } }, message === undefined || message === null ? "" : message),
    action && typeof action.run === "function"
      ? h(
          "button",
          {
            class: "btn btn-sm btn-ghost",
            type: "button",
            onclick: (event) => {
              event.stopPropagation();
              action.run();
              dismiss();
            },
          },
          action.label || "执行",
        )
      : null,
  );
  node.addEventListener("click", dismiss);
  host.appendChild(node);
  if (Number(timeout) > 0) timer = window.setTimeout(dismiss, Number(timeout));
  return dismiss;
}
