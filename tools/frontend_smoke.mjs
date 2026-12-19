#!/usr/bin/env node
// 控制台前端冒烟检查：零依赖的最小 DOM 桩 + fetch 桩，逐个导入并渲染视图。
//
// 专门抓三类静态检查抓不到的缺陷：
// 1. 视图的 render 抛异常（缺字段、拿不到 DOM API、ctx 形状不对）；
// 2. render 返回的不是元素（返回了对象 / undefined / 数组）；
// 3. render 返回的根元素没有任何子节点——面板都构建好了却忘了 append 回根上，
//    浏览器里表现为整页空白，而任何静态检查都发现不了。
//
// 用法: node tools/frontend_smoke.mjs [--root <dir>] [--no-deep] [--quiet]

import { readdirSync, statSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(HERE, "..");
const DEFAULT_ROOT = path.join(REPO_ROOT, "src", "dmsa", "console", "static", "js");
const RENDER_TIMEOUT_MS = 10_000;
const FRAME_BUDGET = 5;

const USAGE = `用法: node tools/frontend_smoke.mjs [选项]

  --root <dir>   扫描目录（默认 src/dmsa/console/static/js）
  --no-deep      只跑默认 ctx，不跑带 params / query 的深链 ctx
  --quiet        只输出问题，不逐模块打印 OK 行
  -h, --help     显示本帮助

退出码: 0 表示全部通过；1 表示存在任何问题；2 表示参数或目录错误。`;

const realSetTimeout = globalThis.setTimeout;
const realClearTimeout = globalThis.clearTimeout;
const NOOP = () => {};

/* ------------------------------------------------------------------ *
 * 事件
 * ------------------------------------------------------------------ */

class StubEvent {
  constructor(type, init = {}) {
    this.type = String(type);
    this.detail = init.detail;
    this.bubbles = Boolean(init.bubbles);
    this.cancelable = Boolean(init.cancelable);
    this.defaultPrevented = false;
    this.target = null;
    this.currentTarget = null;
    this._stopped = false;
  }

  preventDefault() {
    this.defaultPrevented = true;
  }

  stopPropagation() {
    this._stopped = true;
  }

  stopImmediatePropagation() {
    this._stopped = true;
  }
}

class StubCustomEvent extends StubEvent {}

class StubHashChangeEvent extends StubEvent {
  constructor(type, init = {}) {
    super(type, init);
    this.newURL = init.newURL ?? "";
    this.oldURL = init.oldURL ?? "";
  }
}

/* ------------------------------------------------------------------ *
 * 选择器引擎：tag / #id / .class / [attr] / [attr="v"] / :checked / :not()
 * ------------------------------------------------------------------ */

function parseCompound(text) {
  const out = { tag: null, id: null, classes: [], attrs: [], pseudos: [] };
  let index = 0;
  const readIdent = () => {
    const start = index;
    while (index < text.length && /[\w-]/.test(text[index])) index += 1;
    return text.slice(start, index);
  };
  while (index < text.length) {
    const char = text[index];
    if (char === "#") {
      index += 1;
      out.id = readIdent();
    } else if (char === ".") {
      index += 1;
      out.classes.push(readIdent());
    } else if (char === "[") {
      const end = text.indexOf("]", index);
      const inner = text.slice(index + 1, end === -1 ? text.length : end);
      index = end === -1 ? text.length : end + 1;
      const match = inner.match(/^\s*([\w-]+)\s*(?:([~|^$*]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\s"']+)))?\s*$/);
      if (match) {
        out.attrs.push({ name: match[1], op: match[2] ?? null, value: match[3] ?? match[4] ?? match[5] ?? null });
      }
    } else if (char === ":") {
      index += 1;
      const name = readIdent();
      let arg = null;
      if (text[index] === "(") {
        const end = text.indexOf(")", index);
        arg = text.slice(index + 1, end === -1 ? text.length : end);
        index = end === -1 ? text.length : end + 1;
      }
      out.pseudos.push({ name, arg });
    } else if (/[a-zA-Z]/.test(char)) {
      out.tag = readIdent();
    } else {
      index += 1;
    }
  }
  return out;
}

function parseSelector(text) {
  return String(text)
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => part.split(/\s+/).filter(Boolean).map(parseCompound));
}

function matchesCompound(el, sel) {
  if (!el || el.nodeType !== 1) return false;
  if (sel.tag && el.tagName.toLowerCase() !== sel.tag.toLowerCase()) return false;
  if (sel.id && el.id !== sel.id) return false;
  for (const cls of sel.classes) if (!el.classList.contains(cls)) return false;
  for (const attr of sel.attrs) {
    const value = attr.name === "class" ? el.className : el.getAttribute(attr.name);
    if (value === null || value === undefined) return false;
    if (attr.op === null) continue;
    const text = String(value);
    const want = String(attr.value);
    if (attr.op === "=" && text !== want) return false;
    if (attr.op === "^=" && !text.startsWith(want)) return false;
    if (attr.op === "$=" && !text.endsWith(want)) return false;
    if (attr.op === "*=" && !text.includes(want)) return false;
    if (attr.op === "~=" && !text.split(/\s+/).includes(want)) return false;
  }
  for (const pseudo of sel.pseudos) {
    if (pseudo.name === "checked") {
      if (!el.checked) return false;
    } else if (pseudo.name === "disabled") {
      if (!el.disabled) return false;
    } else if (pseudo.name === "not") {
      if (matchesSelector(el, pseudo.arg ?? "")) return false;
    } else {
      return false;
    }
  }
  return true;
}

function matchesChain(el, compounds) {
  if (!compounds.length) return false;
  if (!matchesCompound(el, compounds[compounds.length - 1])) return false;
  let node = el.parentNode;
  for (let index = compounds.length - 2; index >= 0; index -= 1) {
    let found = false;
    while (node && node.nodeType === 1) {
      const current = node;
      node = node.parentNode;
      if (matchesCompound(current, compounds[index])) {
        found = true;
        break;
      }
    }
    if (!found) return false;
  }
  return true;
}

function matchesSelector(el, text) {
  return parseSelector(text).some((chain) => matchesChain(el, chain));
}

/* ------------------------------------------------------------------ *
 * DOM 桩
 * ------------------------------------------------------------------ */

class ClassList {
  constructor() {
    this.set = new Set();
  }

  syncFromString(value) {
    this.set = new Set(String(value ?? "").split(/\s+/).filter(Boolean));
  }

  add(...names) {
    for (const name of names) if (name) this.set.add(String(name));
  }

  remove(...names) {
    for (const name of names) this.set.delete(String(name));
  }

  toggle(name, force) {
    const has = this.set.has(String(name));
    const next = force === undefined ? !has : Boolean(force);
    if (next) this.set.add(String(name));
    else this.set.delete(String(name));
    return next;
  }

  contains(name) {
    return this.set.has(String(name));
  }

  item(index) {
    return [...this.set][index] ?? null;
  }

  get length() {
    return this.set.size;
  }

  toString() {
    return [...this.set].join(" ");
  }
}

function makeStyle() {
  return {
    cssText: "",
    setProperty(name, value) {
      this[name] = String(value);
    },
    getPropertyValue(name) {
      return this[name] ?? "";
    },
    removeProperty(name) {
      const value = this[name] ?? "";
      delete this[name];
      return value;
    },
  };
}

const kebab = (name) => String(name).replace(/[A-Z]/g, (char) => `-${char.toLowerCase()}`);

function makeDataset(el) {
  const store = {};
  return new Proxy(store, {
    get(target, prop) {
      return typeof prop === "string" ? target[prop] : undefined;
    },
    set(target, prop, value) {
      if (typeof prop !== "string") return false;
      target[prop] = String(value);
      el.setAttribute(`data-${kebab(prop)}`, String(value));
      return true;
    },
    deleteProperty(target, prop) {
      if (typeof prop !== "string") return false;
      delete target[prop];
      el.removeAttribute(`data-${kebab(prop)}`);
      return true;
    },
    has(target, prop) {
      return typeof prop === "string" && prop in target;
    },
    ownKeys(target) {
      return Reflect.ownKeys(target);
    },
    getOwnPropertyDescriptor(target, prop) {
      if (typeof prop !== "string" || !(prop in target)) return undefined;
      return { value: target[prop], writable: true, enumerable: true, configurable: true };
    },
  });
}

function makeContext2d() {
  return {
    fillStyle: "",
    strokeStyle: "",
    lineWidth: 1,
    globalAlpha: 1,
    font: "",
    textAlign: "",
    textBaseline: "",
    clearRect: NOOP,
    setTransform: NOOP,
    resetTransform: NOOP,
    save: NOOP,
    restore: NOOP,
    translate: NOOP,
    scale: NOOP,
    rotate: NOOP,
    beginPath: NOOP,
    closePath: NOOP,
    moveTo: NOOP,
    lineTo: NOOP,
    arc: NOOP,
    rect: NOOP,
    stroke: NOOP,
    fill: NOOP,
    fillText: NOOP,
    strokeText: NOOP,
    drawImage: NOOP,
    putImageData: NOOP,
    measureText: (text) => ({ width: String(text).length * 6 }),
    createLinearGradient: () => ({ addColorStop: NOOP }),
    getImageData: () => ({ data: [] }),
  };
}

class StubNode {
  constructor(nodeType, nodeName) {
    this.nodeType = nodeType;
    this.nodeName = nodeName;
    this.childNodes = [];
    this.parentNode = null;
    this.ownerDocument = null;
    this._listeners = new Map();
  }

  get firstChild() {
    return this.childNodes[0] ?? null;
  }

  get lastChild() {
    return this.childNodes[this.childNodes.length - 1] ?? null;
  }

  get children() {
    return this.childNodes.filter((node) => node.nodeType === 1);
  }

  get parentElement() {
    return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null;
  }

  get nextSibling() {
    if (!this.parentNode) return null;
    const index = this.parentNode.childNodes.indexOf(this);
    return this.parentNode.childNodes[index + 1] ?? null;
  }

  get previousSibling() {
    if (!this.parentNode) return null;
    const index = this.parentNode.childNodes.indexOf(this);
    return this.parentNode.childNodes[index - 1] ?? null;
  }

  get isConnected() {
    let node = this;
    while (node.parentNode) node = node.parentNode;
    return node.nodeType === 9;
  }

  insertBefore(child, reference) {
    if (child.nodeType === 11) {
      for (const grandChild of [...child.childNodes]) this.insertBefore(grandChild, reference);
      return child;
    }
    if (child.parentNode) child.parentNode.removeChild(child);
    if (reference === null || reference === undefined) {
      this.childNodes.push(child);
    } else {
      const index = this.childNodes.indexOf(reference);
      if (index === -1) throw new Error("reference node is not a child of this node");
      this.childNodes.splice(index, 0, child);
    }
    child.parentNode = this;
    return child;
  }

  appendChild(child) {
    return this.insertBefore(child, null);
  }

  append(...nodes) {
    for (const node of nodes.flat(Infinity)) {
      if (node === null || node === undefined || node === false || node === true) continue;
      this.appendChild(node instanceof StubNode ? node : document.createTextNode(String(node)));
    }
    return this;
  }

  removeChild(child) {
    const index = this.childNodes.indexOf(child);
    if (index === -1) throw new Error("node is not a child of this node");
    this.childNodes.splice(index, 1);
    child.parentNode = null;
    return child;
  }

  remove() {
    if (this.parentNode) this.parentNode.removeChild(this);
  }

  replaceWith(...nodes) {
    const parent = this.parentNode;
    if (!parent) return;
    const reference = this.nextSibling;
    parent.removeChild(this);
    for (const node of nodes.flat(Infinity)) {
      if (node === null || node === undefined || node === false || node === true) continue;
      parent.insertBefore(node instanceof StubNode ? node : document.createTextNode(String(node)), reference);
    }
  }

  contains(other) {
    let node = other;
    while (node) {
      if (node === this) return true;
      node = node.parentNode;
    }
    return false;
  }

  addEventListener(type, handler) {
    if (typeof handler !== "function") return;
    if (!this._listeners.has(String(type))) this._listeners.set(String(type), new Set());
    this._listeners.get(String(type)).add(handler);
  }

  removeEventListener(type, handler) {
    this._listeners.get(String(type))?.delete(handler);
  }

  dispatchEvent(event) {
    if (!event.target) event.target = this;
    event.currentTarget = this;
    for (const handler of [...(this._listeners.get(event.type) ?? [])]) {
      if (event._stopped) break;
      handler.call(this, event);
    }
    return !event.defaultPrevented;
  }

  get textContent() {
    if (this.nodeType === 3) return this.data;
    return this.childNodes.map((node) => node.textContent).join("");
  }

  set textContent(value) {
    for (const child of [...this.childNodes]) this.removeChild(child);
    if (value !== "" && value !== null && value !== undefined) {
      this.appendChild(document.createTextNode(String(value)));
    }
  }

  querySelectorAll(selector) {
    const found = [];
    const walk = (node) => {
      for (const child of node.childNodes) {
        if (child.nodeType !== 1) continue;
        if (matchesSelector(child, selector)) found.push(child);
        walk(child);
      }
    };
    walk(this);
    return found;
  }

  querySelector(selector) {
    return this.querySelectorAll(selector)[0] ?? null;
  }

  closest(selector) {
    let node = this;
    while (node && node.nodeType === 1) {
      if (matchesSelector(node, selector)) return node;
      node = node.parentNode;
    }
    return null;
  }

  getBoundingClientRect() {
    return { x: 0, y: 0, left: 0, top: 0, right: 640, bottom: 520, width: 640, height: 520 };
  }

  focus() {
    document.activeElement = this;
  }

  blur() {
    if (document.activeElement === this) document.activeElement = document.body;
  }

  click() {
    this.dispatchEvent(new StubEvent("click"));
  }

  scrollIntoView() {}

  setPointerCapture() {}

  releasePointerCapture() {}
}

class StubText extends StubNode {
  constructor(data) {
    super(3, "#text");
    this.data = String(data);
  }
}

class StubFragment extends StubNode {
  constructor() {
    super(11, "#document-fragment");
  }
}

class StubElement extends StubNode {
  constructor(tagName, namespace = null) {
    super(1, String(tagName).toUpperCase());
    this.tagName = String(tagName).toUpperCase();
    this.namespaceURI = namespace;
    this._attrs = new Map();
    this.classList = new ClassList();
    this.style = makeStyle();
    this.dataset = makeDataset(this);
    this.scrollTop = 0;
    this.scrollHeight = 520;
    this.clientWidth = 640;
    this.clientHeight = 520;
    this.offsetWidth = 640;
    this.offsetHeight = 520;
  }

  get id() {
    return this._attrs.get("id") ?? "";
  }

  set id(value) {
    this.setAttribute("id", value);
  }

  get className() {
    return this.classList.toString();
  }

  set className(value) {
    this.classList.syncFromString(value);
    this._attrs.set("class", this.classList.toString());
  }

  setAttribute(name, value) {
    const key = String(name);
    this._attrs.set(key, String(value));
    if (key === "class") this.classList.syncFromString(value);
  }

  getAttribute(name) {
    const value = this._attrs.get(String(name));
    return value === undefined ? null : value;
  }

  removeAttribute(name) {
    const key = String(name);
    this._attrs.delete(key);
    if (key === "class") this.classList.syncFromString("");
  }

  hasAttribute(name) {
    return this._attrs.has(String(name));
  }

  get innerHTML() {
    return this._innerHTML ?? "";
  }

  set innerHTML(value) {
    this._innerHTML = String(value);
    for (const child of [...this.childNodes]) this.removeChild(child);
  }

  get value() {
    return this._attrs.get("value") ?? this._value ?? "";
  }

  set value(next) {
    this._value = String(next);
    this._attrs.set("value", String(next));
  }

  get checked() {
    return this._checked ?? this._attrs.has("checked");
  }

  set checked(next) {
    this._checked = Boolean(next);
    if (next) this._attrs.set("checked", "");
    else this._attrs.delete("checked");
  }

  get disabled() {
    return this._disabled ?? this._attrs.has("disabled");
  }

  set disabled(next) {
    this._disabled = Boolean(next);
    if (next) this._attrs.set("disabled", "");
    else this._attrs.delete("disabled");
  }

  get selected() {
    return this._selected ?? this._attrs.has("selected");
  }

  set selected(next) {
    this._selected = Boolean(next);
    if (next) this._attrs.set("selected", "");
    else this._attrs.delete("selected");
  }

  get type() {
    return this._attrs.get("type") ?? "";
  }

  set type(next) {
    this.setAttribute("type", next);
  }

  get href() {
    return this._attrs.get("href") ?? "";
  }

  set href(next) {
    this.setAttribute("href", next);
  }

  get title() {
    return this._attrs.get("title") ?? "";
  }

  set title(next) {
    this.setAttribute("title", next);
  }

  get placeholder() {
    return this._attrs.get("placeholder") ?? "";
  }

  set placeholder(next) {
    this.setAttribute("placeholder", next);
  }

  get width() {
    return Number(this._attrs.get("width") ?? 0);
  }

  set width(next) {
    this.setAttribute("width", next);
  }

  get height() {
    return Number(this._attrs.get("height") ?? 0);
  }

  set height(next) {
    this.setAttribute("height", next);
  }

  getContext(kind) {
    return kind === "2d" ? makeContext2d() : null;
  }
}

class StubDocument extends StubNode {
  constructor() {
    super(9, "#document");
    this.title = "";
    this.documentElement = new StubElement("html");
    this.head = new StubElement("head");
    this.body = new StubElement("body");
    this.appendChild(this.documentElement);
    this.documentElement.appendChild(this.head);
    this.documentElement.appendChild(this.body);
    this.activeElement = this.body;
  }

  createElement(tag) {
    const el = new StubElement(tag);
    el.ownerDocument = this;
    return el;
  }

  createElementNS(namespace, tag) {
    const el = new StubElement(tag, namespace);
    el.ownerDocument = this;
    return el;
  }

  createTextNode(data) {
    const node = new StubText(data);
    node.ownerDocument = this;
    return node;
  }

  createDocumentFragment() {
    const node = new StubFragment();
    node.ownerDocument = this;
    return node;
  }
}

const document = new StubDocument();
for (const id of [
  "outlet", "nav", "sidebar", "sidebar-foot", "theme-toggle", "refresh", "cmd-trigger",
  "view-title", "view-crumb", "overlay", "drawer", "dialog", "palette", "toasts", "menu-toggle",
]) {
  const host = document.createElement("div");
  host.setAttribute("id", id);
  document.body.appendChild(host);
}

/* ------------------------------------------------------------------ *
 * window / 观察器 / 存储 / 定时器
 * ------------------------------------------------------------------ */

const storage = new Map();
const localStorage = {
  getItem: (key) => (storage.has(String(key)) ? storage.get(String(key)) : null),
  setItem: (key, value) => storage.set(String(key), String(value)),
  removeItem: (key) => storage.delete(String(key)),
  clear: () => storage.clear(),
  key: (index) => [...storage.keys()][index] ?? null,
  get length() {
    return storage.size;
  },
};

const location = {
  origin: "http://127.0.0.1:8765",
  href: "http://127.0.0.1:8765/",
  protocol: "http:",
  host: "127.0.0.1:8765",
  hostname: "127.0.0.1",
  port: "8765",
  pathname: "/",
  search: "",
  hash: "#/overview",
  assign: NOOP,
  replace: NOOP,
  reload: NOOP,
};

function applyUrl(url) {
  const text = String(url ?? "");
  const hashAt = text.indexOf("#");
  const beforeHash = hashAt === -1 ? text : text.slice(0, hashAt);
  const hash = hashAt === -1 ? "" : text.slice(hashAt);
  if (beforeHash) {
    const queryAt = beforeHash.indexOf("?");
    location.pathname = queryAt === -1 ? beforeHash : beforeHash.slice(0, queryAt);
    location.search = queryAt === -1 ? "" : beforeHash.slice(queryAt);
  }
  if (hash) location.hash = hash;
}

const history = {
  state: null,
  length: 1,
  pushState(state, _title, url) {
    this.state = state;
    applyUrl(url);
  },
  replaceState(state, _title, url) {
    this.state = state;
    applyUrl(url);
  },
  back: NOOP,
  forward: NOOP,
  go: NOOP,
};

const pendingTimers = new Map();
let timerSeq = 1;
const fakeTimer = (handler, delay, ...args) => {
  const id = timerSeq;
  timerSeq += 1;
  pendingTimers.set(id, { handler, delay, args });
  return id;
};
const fakeClear = (id) => {
  pendingTimers.delete(id);
};

const pendingFrames = new Map();
let frameSeq = 1;
const requestAnimationFrame = (handler) => {
  const id = frameSeq;
  frameSeq += 1;
  pendingFrames.set(id, handler);
  return id;
};
const cancelAnimationFrame = (id) => {
  pendingFrames.delete(id);
};

/** 有界地执行排队的 rAF 回调：既能覆盖 canvas 绘制路径，又不会因为自调度死循环。 */
function flushFrames(budget) {
  let ran = 0;
  while (pendingFrames.size && ran < budget) {
    const [id, handler] = pendingFrames.entries().next().value;
    pendingFrames.delete(id);
    ran += 1;
    handler(Date.now());
  }
  return ran;
}

class StubMutationObserver {
  constructor(callback) {
    this.callback = callback;
    this.targets = [];
  }

  observe(target, options) {
    this.targets.push({ target, options });
  }

  disconnect() {
    this.targets = [];
  }

  takeRecords() {
    return [];
  }
}

class StubResizeObserver {
  constructor(callback) {
    this.callback = callback;
    this.targets = [];
  }

  observe(target) {
    this.targets.push(target);
  }

  unobserve(target) {
    this.targets = this.targets.filter((item) => item !== target);
  }

  disconnect() {
    this.targets = [];
  }
}

const CSS_VARS = {
  "--accent": "#4f7cff",
  "--accent-2": "#7c5cff",
  "--ok": "#2fa36b",
  "--warn": "#d99a2b",
  "--info": "#3b82f6",
  "--bad": "#d9534f",
  "--border-strong": "#3a3f4b",
  "--fg-muted": "#9aa3b2",
  "--font-sans": "sans-serif",
};

const navigator = {
  userAgent: "dmsa-frontend-smoke",
  language: "zh-CN",
  clipboard: { writeText: async () => {} },
};

const windowListeners = new Map();
const window = {
  document,
  location,
  history,
  navigator,
  localStorage,
  devicePixelRatio: 1,
  innerWidth: 1280,
  innerHeight: 800,
  scrollTo: NOOP,
  addEventListener(type, handler) {
    if (typeof handler !== "function") return;
    if (!windowListeners.has(String(type))) windowListeners.set(String(type), new Set());
    windowListeners.get(String(type)).add(handler);
  },
  removeEventListener(type, handler) {
    windowListeners.get(String(type))?.delete(handler);
  },
  dispatchEvent(event) {
    if (!event.target) event.target = window;
    event.currentTarget = window;
    for (const handler of [...(windowListeners.get(event.type) ?? [])]) {
      if (event._stopped) break;
      handler.call(window, event);
    }
    return !event.defaultPrevented;
  },
  setTimeout: fakeTimer,
  clearTimeout: fakeClear,
  setInterval: fakeTimer,
  clearInterval: fakeClear,
  requestAnimationFrame,
  cancelAnimationFrame,
  matchMedia: (query) => ({
    matches: false,
    media: String(query),
    onchange: null,
    addEventListener: NOOP,
    removeEventListener: NOOP,
    addListener: NOOP,
    removeListener: NOOP,
  }),
  getComputedStyle: () => ({
    getPropertyValue: (name) => CSS_VARS[String(name)] ?? "#4f7cff",
  }),
};

/* ------------------------------------------------------------------ *
 * fetch 桩：按 /api/... 前缀返回可信载荷
 * ------------------------------------------------------------------ */

const NOW = 1_760_000_000;
const requests = [];
const unmatched = new Set();

const HEADLINE = { evidence_recall: 0.62, ndcg: 0.51, misleading_memory_rate: 0.08, mean_tokens: 1200 };
const RUN_META = { dataset: "acme/ds", manifest: "acme-manifest", git_commit: "0f1e2d3c4b5a6978", seed: 17, arms: ["baseline", "candidate"], wall_seconds: 42.5 };
const RUN_SUMMARY = { run_id: "run-1", file: "benchmarks/results/run-1.json", kind: "coding", row_count: 12, size_bytes: 4096, modified_at: NOW, schema_version: 1, headline: HEADLINE, run_metadata: RUN_META };

function runRow(runId, extra = {}) {
  return {
    run_id: runId,
    file: `benchmarks/results/${runId}.json`,
    kind: "coding",
    evaluation_type: "coding",
    row_count: 12,
    size_bytes: 4096,
    modified_at: NOW,
    headline: HEADLINE,
    run_metadata: RUN_META,
    ...extra,
  };
}

function memoryDetail(id) {
  return {
    id,
    scope: "repo-a",
    request_id: "req-1",
    session_id: "sess-1",
    message_id: "msg-1",
    message_index: 0,
    role: "assistant",
    outcome: "success",
    kind: "bug_fix",
    timestamp: NOW,
    revision: 3,
    start: 0,
    end: 120,
    has_vector: true,
    vector_fingerprint: "fp-1",
    vector_dimension: 768,
    paths: ["src/cache.py"],
    symbols: ["CacheStore"],
    symptom: "cache returns stale data",
    root_cause: "revision is not incremented",
    action: "update revision",
    failed_attempts: "",
    validation: "pytest: 3 passed",
    preconditions: "",
    text: "Bug: cache returns stale data",
    source_content: "full source message",
    evidence_fields: [{ field: "symptom", value: "x" }],
    lineage: [{ from: "chunk-0", to: id }],
    stats: [{ hits: 3 }],
    neighbors: [{ ordinal: 1, start: 120, end: 240, preview: "neighbour" }],
  };
}

const datasetFixture = {
  id: "ds-1", name: "Travel", source_path: "travel.jsonl", field_mapping: {},
  splits: [{ name: "smoke", count: 1, seed: 42 }],
};
const systemFixture = { id: "sys-1", name: "Local", adapter_type: "local_python", default_params: { top_k: 3 } };
const runFixture = {
  id: "eval-1", system_id: systemFixture.id, system_snapshot: systemFixture, status: "completed",
  progress: { completed: 1, total: 1, failed: 0 },
};
const experimentFixture = {
  id: "experiment-1", name: "Travel Smoke", dataset_id: datasetFixture.id, split_name: "smoke",
  status: "completed", runs: [runFixture], created_at: "2026-01-01T00:00:00Z",
};
const sampleFixture = { case_id: "CASE-001", category: "酒店", sessions: [], query: "住在哪里？", ground_truth: "上海" };
const PAYLOADS = [
  ["/api/systems", () => ({ items: [systemFixture] })],
  ["/api/experiments/", (path) => {
    if (path.endsWith("/compare")) return { items: [{
      ...runFixture.progress, system_id: systemFixture.id, name: systemFixture.name,
      f1: 1, judge: null, p50_ms: 16, p95_ms: 16, category: sampleFixture.category,
    }] };
    if (path.endsWith("/cases")) return { items: [{ ...sampleFixture, results: [
      { system_id: systemFixture.id, status: "success", prediction: "上海", scores: { f1: 1 } },
    ] }], total: 1 };
    return experimentFixture;
  }],
  ["/api/experiments", () => ({ items: [experimentFixture] })],
  ["/api/datasets/ds-1/samples", () => ({ items: [{ ...sampleFixture, position: 0 }], total: 1, matched: 1 })],
  ["/api/datasets/ds-1/samples/0", () => sampleFixture],
  ["/api/datasets/ds-1", () => datasetFixture],
  ["/api/health", () => ({ status: "ok", database: "/tmp/memory.sqlite", capabilities: { writes: false, jobs: false, models: false, token_required: false } })],
  ["/api/overview", () => ({
    backend: "sqlite",
    modified_at: NOW,
    counts: { chunks: 12, messages: 40, requests: 5, scopes: 2, vectors: 10 },
    vector_coverage: { vectors: 10, chunks: 12, ratio: 0.83, scopes_without_vectors: [{ scope: "repo-b", chunks: 2 }] },
    vector_models: [{ name: "bge-small", dimension: 768, count: 10 }],
    tables: { procedures: 3, exact_terms: 5, rsi_traces: 2 },
    corpus: { corpus_id_prefix: "ab12cd34", corpus_generation: 2, scopes_with_revision: 2 },
    conflicts: { open: 1, resolved: 2 },
  })],
  ["/api/facets", () => ({
    role_counts: [{ name: "assistant", count: 8 }, { name: "user", count: 4 }],
    outcome_counts: [{ name: "success", count: 9 }, { name: "failure", count: 3 }],
    scope_counts: [{ name: "repo-a", count: 8 }, { name: "repo-b", count: 4 }],
  })],
  ["/api/timeline", () => ({ points: [{ bucket: "2026-12-01", chunks: 3 }, { bucket: "2026-12-02", chunks: 5 }, { bucket: "2026-12-03", chunks: 4 }] })],
  ["/api/memories/import", () => ({ imported: 1, skipped: 0 })],
  ["/api/memories", () => ({
    records: [
      { id: "chunk-1", scope: "repo-a", kind: "bug_fix", request_id: "req-1", role: "assistant", has_vector: true, vector_dimension: 768, timestamp: NOW, text: "Bug: cache returns stale data" },
      { id: "chunk-2", scope: "repo-b", kind: "feature_enhancement", request_id: "req-2", role: "user", has_vector: false, timestamp: NOW, text: "Feature: add export" },
    ],
    total: 2,
    page: 1,
    pages: 1,
  })],
  ["/api/memories/", (path) => memoryDetail(decodeURIComponent(path.slice("/api/memories/".length)))],
  ["/api/search/", () => ({
    scope: "repo-a",
    repo: "",
    hits: [{ id: "chunk-1", score: 0.87, channels: ["sparse", "dense"], content: "Bug: cache returns stale data" }],
    items: [{ id: "chunk-1", channels: ["sparse"] }],
    rounds: [{ index: 1, candidates: 12, query: "cache", terms: ["cache"] }],
    trace_id: "trace-1",
    policy_version: "rsi-v3",
    dense_available: true,
    channels: ["sparse", "dense"],
    as_of: { revision: 3, timestamp: NOW },
    scope_revision: 3,
    hops: 1,
    elapsed_ms: 12.5,
  })],
  ["/api/graph", () => ({
    nodes: [
      { id: "chunk:chunk-1", label: "cache returns stale data", kind: "chunk", scope: "repo-a", degree: 3 },
      { id: "symbol:CacheStore", label: "CacheStore", kind: "symbol", scope: "repo-a", degree: 2 },
      { id: "file:src/cache.py", label: "src/cache.py", kind: "file", scope: "repo-a", degree: 1 },
    ],
    edges: [
      { source: "chunk:chunk-1", target: "symbol:CacheStore", weight: 2 },
      { source: "chunk:chunk-1", target: "file:src/cache.py", weight: 1 },
    ],
    counts: { nodes: 3, edges: 2, chunks: 1, targets: 2, lineage: 0 },
    truncated: false,
  })],
  ["/api/governance/trust", () => ({
    count: 1,
    entries: [{ chunk_id: "chunk-1", trust: 0.72, retrieved: 9, confirmed: 6, contradicted: 1, verified: 2, evicted: false, last_used: NOW }],
  })],
  ["/api/governance/effectiveness", () => ({
    observation: "样本不足时各项如实留空。",
    labeled_traces: 4,
    label_recall: 0.5,
    hit_precision: 0.75,
    task_total: 4,
    delivered_total: 2,
    delivered_success: 2,
    delivered_pass_rate: 1,
    undelivered_total: 2,
    undelivered_success: 0,
    undelivered_pass_rate: 0,
    unlabeled_total: 1,
    samples: [{ task_id: "task-1", group: "delivered", outcome: "success", confirmed_delivered: 2, trace_id: "trace-1" }],
  })],
  ["/api/conflicts/resolve", () => ({ applied: true })],
  ["/api/conflicts", () => ({
    conflicts: [{ id: "conflict-1", status: "open", resolution: null, similarity: 0.93, author: "alice", rival_author: "bob", created_at: NOW, resolved_at: null, chunk_id: "chunk-1", rival_chunk_id: "chunk-2" }],
  })],
  ["/api/procedures", () => ({ items: [{ id: "proc-1", scope: "repo-a", title: "cache invalidation", steps: 3 }] })],
  ["/api/consolidations", () => ({ items: [{ id: "cons-1", scope: "repo-a", created_at: NOW }] })],
  ["/api/transfers", () => ({ items: [{ id: "tr-1", scope: "repo-a", created_at: NOW }] })],
  ["/api/consolidate", () => ({ applied: true })],
  ["/api/transfer", () => ({ applied: true })],
  ["/api/reindex", () => ({ applied: true })],
  ["/api/snapshot", () => ({ applied: true })],
  ["/api/scope/delete", () => ({ applied: true })],
  ["/api/eval/templates", () => ({
    templates: [{
      key: "coding",
      title: "编码代理评测",
      description: "本地代理指标",
      module: "benchmarks.coding",
      options: {
        limit: { type: "int", min: 1, max: 100, default: 10 },
        arms: { type: "enum", choices: ["baseline", "candidate"], default: ["baseline"] },
        seeds: { type: "int_list", min: 1, max: 99, default: [1, 2] },
        manifest: { type: "path", default: "datasets/manifests/acme.json" },
        name: { type: "name", default: "console-run.json" },
      },
    }],
  })],
  ["/api/eval/jobs/matrix", () => ({ jobs: [], count: 0, rejected: [], official_score: null, evaluation_type: "coding", badge: "本地代理指标 · 非官方成绩" })],
  ["/api/eval/jobs", () => ({
    jobs: [{
      job_id: "job-1",
      name: "coding",
      status: "succeeded",
      started_at: NOW,
      finished_at: NOW + 120,
      exit_code: 0,
      log_available: true,
      argv: ["-m", "benchmarks.coding"],
      params: { limit: 10 },
      batch_id: null,
      queue_position: null,
    }],
  })],
  ["/api/eval/jobs/", (path) => {
    const rest = path.slice("/api/eval/jobs/".length);
    if (rest.endsWith("/log")) return { offset: 0, text: "log line\n" };
    if (rest.endsWith("/cancel")) return { ok: true };
    return { job_id: decodeURIComponent(rest), name: "coding", status: "succeeded", started_at: NOW, finished_at: NOW + 120, exit_code: 0, log_available: true, argv: [], params: {}, result: { ok: true } };
  }],
  ["/api/eval/runs/", (path) => {
    const rest = path.slice("/api/eval/runs/".length);
    if (rest.endsWith("/rows")) {
      return {
        items: [
          { task_id: "task-1", arm: "baseline", kind: "bug", noise: "low", question_type: "q1", evidence_recall: 0.5, misleading_memory: false, query: "why is the cache stale" },
          { task_id: "task-2", arm: "candidate", kind: "feature", noise: "high", question_type: "q2", evidence_recall: 0.75, misleading_memory: true, query: "how to export cache" },
        ],
        total: 2,
        page: 1,
        pages: 1,
        page_size: 40,
      };
    }
    return {
      summary: RUN_SUMMARY,
      evaluation_type: "coding",
      official_score: null,
      badge: "本地代理指标 · 非官方成绩",
      metrics_by_arm_and_noise: { baseline: { low: { evidence_recall: 0.5 }, high: { evidence_recall: 0.4 } }, candidate: { low: { evidence_recall: 0.7 }, high: { evidence_recall: 0.6 } } },
      metrics_by_task_kind: { bug: { evidence_recall: 0.55 }, feature: { evidence_recall: 0.65 } },
      noise_degradation_low_to_high: { baseline: 0.1, candidate: 0.1 },
      noise_levels: { low: 6, high: 6 },
      metrics_detail: { by_question_type: { q1: 1, q2: 1 }, evidence_recall: 0.62 },
    };
  }],
  ["/api/eval/runs", () => ({ runs: [runRow("run-1"), runRow("run-2", { evaluation_type: "vertical" })], total: 2 })],
  ["/api/eval/compare", () => ({
    baseline: "run-1",
    runs: [runRow("run-1"), runRow("run-2")],
    deltas: { evidence_recall: { "run-2": 0.12 }, ndcg: { "run-2": -0.04 } },
    official_score: null,
    badge: "本地代理指标 · 非官方成绩",
  })],
  ["/api/eval/leaderboard", () => ({
    metric: "evidence_recall",
    higher_is_better: true,
    metrics: [{ key: "evidence_recall", count: 2, higher_is_better: true }, { key: "ndcg", count: 1, higher_is_better: true }],
    evaluation_types: ["coding", "vertical"],
    rows: [{ ...runRow("run-1"), rank: 1, value: 0.62 }],
    unranked: [{ run_id: "run-2", kind: "coding", evaluation_type: "coding", reason: "metric_not_available", available_metrics: ["ndcg"] }],
    ranked: 1,
    total: 2,
    official_score: null,
    badge: "本地代理指标 · 非官方成绩",
  })],
  ["/api/datasets/", (path) => {
    if (path.endsWith("/files")) {
      return { key: "acme/ds", path: ".", depth: 1, limit: 200, items: [{ path: "train.jsonl", name: "train.jsonl", kind: "file", bytes: 128, modified_at: NOW }, { path: "sub", name: "sub", kind: "dir", bytes: 0, modified_at: NOW }], total: 2, skipped: 0, truncated: false };
    }
    if (path.endsWith("/preview")) {
      return { key: "acme/ds", path: "train.jsonl", bytes: 128, suffix: ".jsonl", preview: true, kind: "jsonl", records: [{ a: 1 }, { a: 2 }], record_count: 2, truncated: false };
    }
    return {};
  }],
  ["/api/datasets", () => ({
    registered: [datasetFixture],
    items: [{ key: "acme/ds", source: "datasets", kind: "github", repo: "acme/ds", url: "https://github.com/acme/ds", license: "mit", note: "fixture", path: "datasets/external/acme__ds", bytes: 4096, files: 2, status: "ok", available: true }],
    total: 1,
    available: 1,
    sources: { datasets: 1 },
    manifests: { datasets: "datasets/_manifest.json", vertical: "data/vertical-eval/MANIFEST.json" },
  })],
  ["/api/manifests/", (path) => {
    const rest = path.slice("/api/manifests/".length);
    if (rest.endsWith("/export")) {
      return { manifest_id: "acme-manifest", path: "datasets/manifests/acme-manifest.json", bytes: 512, manifest: { schema_version: 1, dataset: "acme/ds", license: "mit", noise_counts: { "0": 1 }, tasks: [{ id: "task-1", query: "why is the cache stale" }] } };
    }
    if (rest.endsWith("/distractors")) {
      return { task_id: "task-1", mode: "append", generated: [{ kind: "irrelevant", text: "noise" }], task_distractors: 1 };
    }
    return { manifest_id: decodeURIComponent(rest), tasks: 1, distractors: 0, bytes: 512 };
  }],
  ["/api/manifests", () => ({
    items: [{ manifest_id: "acme-manifest", valid: true, tasks: 1, distractors: 0, noise_counts: { "0": 1 }, bytes: 512, modified_at: NOW }],
    total: 1,
    root: "datasets/manifests",
  })],
  ["/api/rsi/policy", () => ({ scope: "repo-a", version: "rsi-v3", source: "active", available: true, policy: { max_chars: 4000, max_tokens: 1200, top_k: 10 }, fields: ["max_chars", "max_tokens", "top_k"] })],
  ["/api/rsi/events", () => ({ items: [{ kind: "activated", created_at: NOW, payload: { version: "rsi-v3" } }, { kind: "replay_passed", created_at: NOW - 60, payload: {} }] })],
  ["/api/rsi/diagnostics", () => ({
    labeled_traces: 4,
    feedback: { coarse_chunk: { failures: 2, success_counterexamples: 1, slices: 2 } },
    diagnoses: [{ kind: "coarse_chunk", failures: 2, success_counterexamples: 1, slices: 2 }],
  })],
  ["/api/rsi/task-results", () => ({ available: true, summary: { total: 4, success: 3, failure: 1 } })],
  ["/api/rsi/evolve", () => ({ job_id: "job-2", name: "evolve", status: "running" })],
  ["/api/rsi/meta-compare", () => ({ job_id: "job-3", name: "meta-compare", status: "running" })],
  ["/api/rsi/rollback", () => ({ ok: true })],
  ["/api/rsi/traces/", (path) => ({
    trace_id: decodeURIComponent(path.slice("/api/rsi/traces/".length)),
    query: "why is the cache stale",
    top_k: 5,
    hits: [{ id: "chunk-1" }],
    repo: "acme/ds",
    task_id: "task-1",
    policy: "rsi-v3",
    corpus_hash: "corpus-1",
    created_at: NOW,
    labeled: false,
    evidence: [{ id: "chunk-1", role: "chunk", preview: "cache returns stale data" }],
    relevant_ids: [],
    task_result: [{ task_id: "task-1", outcome: "success", tokens: 320 }],
  })],
  ["/api/rsi/traces", () => ({
    items: [{ trace_id: "trace-1", created_at: NOW, query: "why is the cache stale", hits: [{ id: "chunk-1" }], labeled: false, outcome: "", kind: "" }],
    total: 1,
    page: 1,
    pages: 1,
    available: true,
  })],
  ["/api/training/cases", () => ({ items: [], total: 0, page: 1, pages: 1, available: true, replay_ready: 0 })],
  ["/api/training/labels", () => ({ stored: true, labeled_by: "annotator-7", attribution: { confirmed: ["chunk-1"], contradicted: [] } })],
  ["/api/training/import-eval-case", () => ({ trace_id: "trace-2", scope: "repo-a", hits: [{ id: "chunk-1" }] })],
  ["/api/training/sandbox", () => ({
    accepted: true,
    activated: false,
    cases: 4,
    top_k: 100,
    report_hash: "report-hash-1",
    baseline_version: "rsi-v2",
    candidate_version: "rsi-v3",
    overrides: { top_k: 20 },
    metrics: { mean_recall_before: 0.4, mean_recall_after: 0.5, mean_ndcg_before: 0.3, mean_ndcg_after: 0.42, tokens_before: 1200, tokens_after: 1100 },
    policy: { max_chars: 4000, top_k: 20 },
    report: { cases: [] },
  })],
  ["/api/audit", () => ({
    items: [{ id: 1, created_at: NOW, actor: "token:ab12", action: "governance.forget", method: "POST", path: "/api/scope/delete", scope: "repo-a", status: 200, ok: true, duration_ms: 12.5, detail: "" }],
    total: 1,
    page: 1,
    pages: 1,
    available: true,
  })],
];

function payloadFor(method, pathname) {
  const target = pathname.replace(/\/+$/, "") || "/";
  for (const [prefix, build] of PAYLOADS) {
    if (target === prefix || target.startsWith(prefix)) {
      if (prefix.endsWith("/") && target === prefix.slice(0, -1)) continue;
      return build(target);
    }
  }
  unmatched.add(`${method} ${target}`);
  return {};
}

async function stubFetch(input, init = {}) {
  const url = String(input);
  const method = String(init?.method ?? "GET").toUpperCase();
  const [pathname] = url.split("?");
  const payload = payloadFor(method, pathname);
  requests.push(`${method} ${pathname}`);
  const body = JSON.stringify(payload ?? {});
  return {
    ok: true,
    status: 200,
    statusText: "OK",
    url,
    headers: new Map([["content-type", "application/json"]]),
    async text() {
      return body;
    },
    async json() {
      return payload ?? {};
    },
  };
}

/* ------------------------------------------------------------------ *
 * 安装全局
 * ------------------------------------------------------------------ */

const globals = {
  window,
  document,
  Node: StubNode,
  Element: StubElement,
  HTMLElement: StubElement,
  HTMLInputElement: StubElement,
  HTMLTextAreaElement: StubElement,
  DocumentFragment: StubFragment,
  Text: StubText,
  Event: StubEvent,
  CustomEvent: StubCustomEvent,
  HashChangeEvent: StubHashChangeEvent,
  MutationObserver: StubMutationObserver,
  ResizeObserver: StubResizeObserver,
  localStorage,
  navigator,
  getComputedStyle: window.getComputedStyle,
  matchMedia: window.matchMedia,
  requestAnimationFrame,
  cancelAnimationFrame,
  fetch: stubFetch,
  setTimeout: fakeTimer,
  clearTimeout: fakeClear,
  setInterval: fakeTimer,
  clearInterval: fakeClear,
};

for (const [key, value] of Object.entries(globals)) {
  Object.defineProperty(globalThis, key, { value, configurable: true, writable: true, enumerable: false });
}

/* ------------------------------------------------------------------ *
 * 运行
 * ------------------------------------------------------------------ */

const asyncFailures = [];
process.on("unhandledRejection", (reason) => {
  asyncFailures.push(`unhandledRejection: ${reason?.stack ?? reason}`);
});
process.on("uncaughtException", (error) => {
  asyncFailures.push(`uncaughtException: ${error?.stack ?? error}`);
});

function parseArgs(argv) {
  const options = { root: DEFAULT_ROOT, deep: true, quiet: false, help: false, unknown: "" };
  for (const arg of argv) {
    if (arg === "--root") options.root = null;
    else if (arg.startsWith("--root=")) options.root = path.resolve(arg.slice("--root=".length));
    else if (arg === "--no-deep") options.deep = false;
    else if (arg === "--quiet") options.quiet = true;
    else if (arg === "--help" || arg === "-h") options.help = true;
    else options.unknown = arg;
  }
  return options;
}

function collectModules(root, subdirs) {
  const found = [];
  for (const subdir of subdirs) {
    const dir = path.join(root, subdir);
    if (!existsSync(dir) || !statSync(dir).isDirectory()) continue;
    for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => (a.name < b.name ? -1 : 1))) {
      if (entry.isFile() && /\.(js|mjs)$/.test(entry.name)) found.push({ file: path.join(dir, entry.name), group: subdir });
    }
  }
  return found;
}

function isElementLike(value) {
  return Boolean(value) && typeof value === "object" && value.nodeType === 1 && typeof value.appendChild === "function";
}

function withTimeout(promise, ms, label) {
  return new Promise((resolve, reject) => {
    const timer = realSetTimeout(() => reject(new Error(`${label} 超时（${ms}ms）`)), ms);
    promise.then(
      (value) => {
        realClearTimeout(timer);
        resolve(value);
      },
      (error) => {
        realClearTimeout(timer);
        reject(error);
      },
    );
  });
}

const navigations = [];
let refreshes = 0;

function buildContext({ params = {}, query = {} } = {}) {
  return {
    route: { pattern: "/", path: "/", title: "smoke", group: "smoke", hidden: true, load: () => Promise.resolve(null) },
    params: { datasetId: datasetFixture.id, experimentId: experimentFixture.id, ...params },
    query,
    path: "/",
    navigate: (target) => navigations.push(String(target)),
    refresh: () => {
      refreshes += 1;
    },
  };
}

const CONTEXTS = [
  ["默认", () => buildContext()],
  [
    "深链",
    () =>
      buildContext({
        params: { runId: "run-1", chunkId: "chunk-1" },
        query: {
          q: "cache",
          scope: "repo-a",
          mode: "sparse",
          key: "acme/ds",
          id: "acme-manifest",
          ids: "run-1,run-2",
          metric: "evidence_recall",
          evaluation_type: "coding",
          trace_id: "trace-1",
          path: "",
          depth: "1",
          limit: "200",
          file: "train.jsonl",
          page: "1",
          source: "",
          available: "",
        },
      }),
  ],
];

const comparisonViews = new Map([
  ["datasets.js", "数据集中心"],
  ["dataset-detail.js", "CASE-001"],
  ["systems.js", "已接入项目"],
  ["runs.js", "实验记录"],
  ["run-detail.js", "实时日志"],
  ["run-compare.js", "逐题对比"],
  ["leaderboards.js", "项目排名"],
]);

async function runModule(entry, root) {
  const rel = path.relative(root, entry.file).split(path.sep).join("/");
  const isView = entry.group === "views";
  let mod;
  try {
    mod = await import(pathToFileURL(entry.file).href);
  } catch (error) {
    return { rel, group: entry.group, ok: false, message: `导入失败：${error?.stack ?? error}` };
  }
  if (!("render" in mod)) {
    return { rel, group: entry.group, ok: true, kind: "仅导入" };
  }
  if (typeof mod.render !== "function") {
    return {
      rel,
      group: entry.group,
      ok: false,
      message: `导出了 render 但它不是函数（typeof=${typeof mod.render}）：路由会按 module.render(ctx) 调用，对象会让整个视图渲染失败`,
    };
  }

  let children = 0;
  for (const [label, makeCtx] of CONTEXTS) {
    let result;
    try {
      result = await withTimeout(mod.render(makeCtx()), RENDER_TIMEOUT_MS, `${rel} render(${label})`);
    } catch (error) {
      return { rel, group: entry.group, ok: false, message: `${label}：render 抛出异常：${error?.stack ?? error}` };
    }
    if (!isElementLike(result)) {
      return {
        rel,
        group: entry.group,
        ok: false,
        message: `${label}：render 返回值不是元素（nodeType=${result?.nodeType}，typeof=${typeof result}）`,
      };
    }
    children = Math.max(children, result.childNodes.length);
    const evaluationContent = {
      "datasets.js": "本地清单",
      "dataset-detail.js": "CASE-001",
      "systems.js": "Local",
      "runs.js": "Travel Smoke",
      "run-detail.js": "实时日志",
      "run-compare.js": "CASE-001",
      "leaderboards.js": "项目排名",
    }[path.basename(entry.file)];
    // 报告和榜单在渲染外框后异步填充表格，等当前桩请求的微任务执行完。
    if (evaluationContent) await new Promise((resolve) => setImmediate(resolve));
    if (evaluationContent && !result.textContent.includes(evaluationContent)) {
      return { rel, group: entry.group, ok: false, message: `${label}：没有渲染预期评测内容 ${evaluationContent}，${result.textContent.slice(0, 150)}` };
    }
    if (isView && result.childNodes.length === 0) {
      return {
        rel,
        group: entry.group,
        ok: false,
        message: `${label}：render 返回的根元素没有任何子节点——面板构建了却没有 append 回根上，浏览器里是整页空白`,
      };
    }
    try {
      flushFrames(FRAME_BUDGET);
    } catch (error) {
      return { rel, group: entry.group, ok: false, message: `${label}：requestAnimationFrame 回调抛错：${error?.stack ?? error}` };
    }
  }
  const expected = comparisonViews.get(path.basename(entry.file));
  if (isView && expected) {
    const before = requests.length;
    const ctx = buildContext({
      params: { datasetId: "demo-memory", experimentId: "preview-travel-01" },
      query: { preview: "1" },
    });
    try {
      const preview = await withTimeout(mod.render(ctx), RENDER_TIMEOUT_MS, `${rel} preview`);
      await new Promise((resolve) => setImmediate(resolve));
      flushFrames(FRAME_BUDGET);
      preview.destroy?.();
      if (requests.length !== before || !preview.textContent.includes("交互预览") || !preview.textContent.includes(expected)) {
        throw Error(`预览应独立展示「${expected}」，实际请求 ${requests.slice(before).join(", ")}，内容 ${preview.textContent.slice(0, 150)}`);
      }
    } catch (error) {
      return { rel, group: entry.group, ok: false, message: `差旅预览：${error.message}` };
    }
  }
  return { rel, group: entry.group, ok: true, kind: isView ? "视图" : "render", children };
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.help) {
    console.log(USAGE);
    return 0;
  }
  if (options.unknown) {
    console.error(`未知参数：${options.unknown}\n\n${USAGE}`);
    return 2;
  }
  if (options.root === null) {
    console.error("--root 需要形如 --root=<dir> 的取值");
    return 2;
  }
  if (!existsSync(options.root) || !statSync(options.root).isDirectory()) {
    console.error(`扫描目录不存在：${options.root}`);
    return 2;
  }
  if (!options.deep) CONTEXTS.length = 1;

  const entries = collectModules(options.root, ["views", "charts", "components"]);
  if (!entries.length) {
    console.error(`在 ${options.root} 下没有找到 views/charts/components 模块`);
    return 2;
  }

  const results = [];
  for (const entry of entries) results.push(await runModule(entry, options.root));

  const views = results.filter((item) => item.group === "views");
  const failures = results.filter((item) => !item.ok);
  const rendered = results.filter((item) => item.kind === "视图" || item.kind === "render");

  console.log(
    `[frontend_smoke] root=${path.relative(REPO_ROOT, options.root) || "."} modules=${entries.length} views=${views.length} rendered=${rendered.length} passes=${CONTEXTS.length}`,
  );
  if (!options.quiet) {
    for (const item of results) {
      const tail = item.ok
        ? `${item.kind}${item.children === undefined ? "" : `，根子节点=${item.children}`}`
        : "失败";
      console.log(`${item.ok ? "OK  " : "FAIL"} ${item.rel.padEnd(40)} ${tail}`);
    }
  }

  if (unmatched.size) {
    console.log(`\n[frontend_smoke] 提示：${unmatched.size} 个接口没有专属桩载荷（返回 {}），建议补齐：`);
    for (const item of [...unmatched].sort()) console.log(`  WARN ${item}`);
  }

  if (!failures.length && !asyncFailures.length) {
    console.log(
      `\n[frontend_smoke] 全部通过：${rendered.length} 个 render 全部返回带子节点的元素，fetch 桩共响应 ${requests.length} 次请求。`,
    );
    return 0;
  }

  console.log(`\n[frontend_smoke] 发现 ${failures.length + asyncFailures.length} 个问题：`);
  for (const item of failures) console.log(`  ERROR ${item.rel}  ${item.message}`);
  for (const message of asyncFailures) console.log(`  ERROR ${message}`);
  return 1;
}

main().then(
  (code) => {
    process.exitCode = code;
  },
  (error) => {
    console.error(`[frontend_smoke] 运行器自身崩溃：${error?.stack ?? error}`);
    process.exitCode = 1;
  },
);
