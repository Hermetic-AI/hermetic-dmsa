// DOM 小工具：元素工厂、挂载与清理。全部走 textContent，杜绝注入。

/**
 * 创建元素。
 * @param {string} tag
 * @param {Record<string, any>} [attrs] 支持 class / style(对象或字符串) / dataset / on* 事件 / html(仅静态可信片段)
 * @param {...(Node|string|number|null|undefined|Array)} children
 * @returns {HTMLElement}
 */
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) {
    children.unshift(attrs);
    attrs = null;
  }
  if (attrs) {
    for (const [key, value] of Object.entries(attrs)) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") {
        el.className = Array.isArray(value) ? value.filter(Boolean).join(" ") : String(value);
      } else if (key === "style") {
        if (typeof value === "string") el.style.cssText = value;
        else for (const [prop, val] of Object.entries(value)) el.style.setProperty(prop, String(val));
      } else if (key === "dataset") {
        for (const [prop, val] of Object.entries(value)) el.dataset[prop] = String(val);
      } else if (key.startsWith("on") && typeof value === "function") {
        el.addEventListener(key.slice(2).toLowerCase(), value);
      } else if (key === "html") {
        el.innerHTML = String(value);
      } else if (value === true) {
        el.setAttribute(key, "");
      } else {
        el.setAttribute(key, String(value));
      }
    }
  }
  append(el, children);
  return el;
}

/** 创建文档片段。 */
export function frag(...children) {
  const fragment = document.createDocumentFragment();
  append(fragment, children);
  return fragment;
}

/** 递归追加子节点，忽略 null/undefined/false。 */
export function append(parent, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false || child === true) continue;
    parent.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return parent;
}

/** 清空元素内容。 */
export function clear(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
  return el;
}

/** 用新内容替换元素内容。 */
export function replace(el, ...children) {
  clear(el);
  append(el, children);
  return el;
}

export const qs = (selector, root = document) => root.querySelector(selector);
export const qsa = (selector, root = document) => Array.from(root.querySelectorAll(selector));

/** 创建 SVG 元素（图表用）。 */
export function svg(tag, attrs = {}, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    el.setAttribute(key, String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

/** 给元素加一次性动画类。 */
export function pulse(el, className = "view-enter") {
  el.classList.remove(className);
  void el.offsetWidth;
  el.classList.add(className);
  return el;
}
