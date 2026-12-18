// Hash 路由：注册表、解析、匹配、导航与渲染（视图懒加载）。

import { h, replace, clear } from "./dom.js";
import { describeError } from "./api.js";
import { skeletonPanel } from "./components/skeleton.js";

const registry = new Map();
const listeners = new Set();
let outlet = null;
let contextBuilder = () => ({});
let currentRoute = null;
let renderToken = 0;
let activeView = null;

/** 释放上一个视图：调用 destroy 钩子并广播 console:dispose。 */
function disposeActive() {
  const view = activeView;
  activeView = null;
  if (view && typeof view.destroy === "function") {
    try {
      view.destroy();
    } catch {
      // 清理失败不应阻塞下一次渲染
    }
  }
  window.dispatchEvent(new CustomEvent("console:dispose"));
}

/**
 * 注册路由。
 * @param {string} pattern 例如 "/memories" 或 "/eval/runs/:runId"
 * @param {{title: string, group: string, icon?: string, description?: string, hidden?: boolean, load: () => Promise<any>}} def
 */
export function registerRoute(pattern, def) {
  registry.set(normalize(pattern), { pattern: normalize(pattern), ...def });
}

export function allRoutes() {
  return Array.from(registry.values());
}

function normalize(path) {
  if (!path) return "/";
  const clean = path.startsWith("/") ? path : `/${path}`;
  return clean.length > 1 && clean.endsWith("/") ? clean.slice(0, -1) : clean;
}

/** 解析 hash：#/a/b?x=1 → {path, query} */
export function parseHash(hash) {
  const raw = (hash || "").replace(/^#/, "");
  const [pathPart, queryPart = ""] = raw.split("?");
  const query = {};
  for (const [key, value] of new URLSearchParams(queryPart).entries()) {
    if (key in query) {
      query[key] = Array.isArray(query[key]) ? [...query[key], value] : [query[key], value];
    } else {
      query[key] = value;
    }
  }
  return { path: normalize(pathPart || "/"), query };
}

/** 按模式匹配路径，返回 {def, params} 或 null。 */
export function match(path) {
  const segments = normalize(path).split("/").filter(Boolean);
  for (const def of registry.values()) {
    const pattern = def.pattern.split("/").filter(Boolean);
    if (pattern.length !== segments.length) continue;
    const params = {};
    let ok = true;
    for (let i = 0; i < pattern.length; i += 1) {
      const expected = pattern[i];
      if (expected.startsWith(":")) {
        params[expected.slice(1)] = decodeURIComponent(segments[i]);
      } else if (expected !== segments[i]) {
        ok = false;
        break;
      }
    }
    if (ok) return { def, params };
  }
  return null;
}

/** 跳转到指定路由。 */
export function navigate(path, { replace: replaceHistory = false } = {}) {
  const target = `#${normalize(path)}`;
  if (window.location.hash === target) {
    render();
    return;
  }
  if (replaceHistory) window.history.replaceState(null, "", target);
  else window.location.hash = target;
}

/** 当前路由信息。 */
export function current() {
  return currentRoute;
}

/** 订阅路由变化。 */
export function onRoute(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** 重新渲染当前视图。 */
export function render() {
  return renderCurrent();
}

async function renderCurrent() {
  if (!outlet) return;
  const token = ++renderToken;
  const { path, query } = parseHash(window.location.hash);
  const found = match(path) || match("/404");
  if (!found) {
    disposeActive();
    replace(outlet, notFound(path));
    return;
  }
  const { def, params } = found;
  currentRoute = { ...def, path, params, query };
  listeners.forEach((fn) => fn(currentRoute));
  disposeActive();
  replace(outlet, skeletonPanel({ rows: 4 }));
  try {
    const module = await def.load();
    if (token !== renderToken) return;
    const ctx = {
      ...contextBuilder(),
      route: def,
      params,
      query,
      path,
      navigate,
      refresh: () => renderCurrent(),
    };
    const view = await module.render(ctx);
    if (token !== renderToken) { view.destroy?.(); return; }
    clear(outlet);
    outlet.appendChild(view);
    activeView = view;
  } catch (error) {
    if (token !== renderToken) return;
    replace(outlet, errorPanel(def, error));
  }
}

function notFound(path) {
  return h(
    "div",
    { class: "panel span-12" },
    h("div", { class: "panel-title" }, "页面不存在"),
    h("div", { class: "panel-sub mono" }, path),
    h(
      "div",
      { class: "panel-body" },
      h("p", { class: "muted" }, "该路由尚未注册，或链接已过期。"),
      h("button", { class: "btn", onclick: () => navigate("/overview") }, "返回概览"),
    ),
  );
}

function errorPanel(def, error) {
  return h(
    "div",
    { class: "panel span-12" },
    h("div", { class: "panel-head" },
      h("div", {},
        h("div", { class: "panel-title" }, `${def.title} 加载失败`),
        h("div", { class: "panel-sub" }, describeError(error)),
      ),
    ),
    h(
      "div",
      { class: "panel-body" },
      // 短句在面板头部；堆栈默认折叠，需要排查时再展开。
      h("details", {},
        h("summary", { class: "muted" }, "技术细节（堆栈）"),
        h("pre", { class: "code" }, String(error?.stack || error?.message || error)),
      ),
      h("button", { class: "btn", onclick: () => renderCurrent() }, "重试"),
    ),
  );
}

/** 启动路由：监听 hashchange 并首次渲染。 */
export function start(target, buildContext) {
  outlet = target;
  contextBuilder = buildContext || (() => ({}));
  window.addEventListener("hashchange", () => {
    renderCurrent();
  });
  if (!window.location.hash) window.history.replaceState(null, "", "#/overview");
  return renderCurrent();
}
