// 命令面板：registerCommands / clearCommands / initPalette / openPalette / closePalette。
// 契约：
// - 命令 = {id, group, label, hint, run}；registerCommands 中同 id 后注册覆盖先注册。
// - initPalette({getCommands}) 把动态命令与已注册命令合并（已注册优先），并在 #palette 内搭好
//   .palette-input / .palette-list / .palette-hint，接管 Ctrl/Cmd+K、Esc、↑/↓、Enter 与输入过滤。
// - 过滤对 label / group / hint 做大小写不敏感匹配；按 group 分组，当前项加 .is-active；
//   回车或点击会先 run() 再关闭（run 抛错也会关闭，不会把面板卡住）。
// - 未调用 initPalette 就 openPalette 也不会抛错：会按已注册命令懒初始化。

import { h, qs, replace } from "../dom.js";

const registered = new Map();
let dynamicCommands = () => [];
let root = null;
let input = null;
let list = null;
let visible = [];
let activeIndex = 0;
let restoreFocus = null;

function toList(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}

function allCommands() {
  const merged = new Map();
  for (const command of toList(dynamicCommands())) {
    if (command && command.id !== undefined && command.id !== null) merged.set(String(command.id), command);
  }
  for (const [id, command] of registered) merged.set(id, command);
  return Array.from(merged.values());
}

function isOpen() {
  return Boolean(root && root.classList.contains("is-open"));
}

function ensureDom() {
  if (root) return true;
  root = qs("#palette");
  if (!root) return false;
  input = h("input", {
    class: "palette-input",
    type: "text",
    placeholder: "搜索或执行命令…",
    "aria-label": "命令面板",
    autocomplete: "off",
    spellcheck: "false",
  });
  list = h("div", { class: "palette-list", role: "listbox" });
  const hint = h(
    "div",
    { class: "palette-hint" },
    h("span", {}, h("kbd", {}, "↑"), " ", h("kbd", {}, "↓"), " 选择"),
    h("span", {}, h("kbd", {}, "Enter"), " 执行"),
    h("span", {}, h("kbd", {}, "Esc"), " 关闭"),
  );
  replace(root, input, list, hint);
  input.addEventListener("input", () => {
    activeIndex = 0;
    render();
  });
  document.addEventListener("keydown", onKeydown);
  document.addEventListener("click", onDocumentClick);
  return true;
}

function setActive(index) {
  if (!visible.length) return;
  activeIndex = ((index % visible.length) + visible.length) % visible.length;
  Array.from(list.querySelectorAll(".palette-item[data-index]")).forEach((node) => {
    node.classList.toggle("is-active", Number(node.dataset.index) === activeIndex);
  });
  list.querySelector(`.palette-item[data-index="${activeIndex}"]`)?.scrollIntoView?.({ block: "nearest" });
}

function render() {
  if (!root) return;
  const query = (input.value || "").trim().toLowerCase();
  const matches = allCommands().filter((command) => {
    if (!query) return true;
    return [command.label, command.group, command.hint].some((field) =>
      String(field ?? "").toLowerCase().includes(query),
    );
  });
  visible = matches;
  if (activeIndex >= matches.length) activeIndex = 0;

  const nodes = [];
  let group = null;
  matches.forEach((command, index) => {
    const name = command.group || "命令";
    if (name !== group) {
      group = name;
      nodes.push(h("div", { class: "palette-group" }, name));
    }
    nodes.push(
      h(
        "div",
        {
          class: ["palette-item", index === activeIndex ? "is-active" : ""],
          role: "option",
          dataset: { index: String(index) },
          onmouseenter: () => setActive(index),
          onclick: () => run(command),
        },
        h("span", { class: "truncate" }, command.label ?? String(command.id ?? "")),
        command.hint ? h("span", { class: "dim mono push" }, command.hint) : null,
      ),
    );
  });
  if (!matches.length) {
    nodes.push(
      h("div", { class: "palette-item dim", style: { cursor: "default" } }, query ? "没有匹配的命令" : "暂无可用命令"),
    );
  }
  replace(list, nodes);
}

function run(command) {
  try {
    command?.run?.();
  } finally {
    closePalette();
  }
}

function onKeydown(event) {
  if ((event.ctrlKey || event.metaKey) && String(event.key).toLowerCase() === "k") {
    event.preventDefault();
    if (isOpen()) closePalette();
    else openPalette();
    return;
  }
  if (!isOpen()) return;
  if (event.key === "Escape") {
    event.preventDefault();
    closePalette();
  } else if (event.key === "ArrowDown") {
    event.preventDefault();
    setActive(activeIndex + 1);
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    setActive(activeIndex - 1);
  } else if (event.key === "Enter") {
    event.preventDefault();
    const command = visible[activeIndex];
    if (command) run(command);
  }
}

function onDocumentClick(event) {
  if (!isOpen()) return;
  const target = event.target;
  if (target instanceof Node && (root.contains(target) || target.closest?.("#cmd-trigger"))) return;
  closePalette();
}

/**
 * 注册命令（同 id 覆盖）。
 * @param {Array<{id: string, group?: string, label?: string, hint?: string, run?: () => void}>} commands
 */
export function registerCommands(commands) {
  for (const command of toList(commands)) {
    if (command.id === undefined || command.id === null) continue;
    registered.set(String(command.id), command);
  }
  if (root) {
    activeIndex = 0;
    render();
  }
}

/** 清空已注册命令。 */
export function clearCommands() {
  registered.clear();
  if (root) {
    activeIndex = 0;
    render();
  }
}

/**
 * 初始化面板 DOM 与全局快捷键。
 * @param {{getCommands?: () => Array<any>}} [options]
 */
export function initPalette({ getCommands } = {}) {
  dynamicCommands = typeof getCommands === "function" ? getCommands : () => [];
  if (ensureDom()) {
    activeIndex = 0;
    render();
  }
}

/** 打开命令面板（未初始化时懒初始化；#palette 不存在时静默返回）。 */
export function openPalette() {
  if (!ensureDom() || isOpen()) return;
  restoreFocus = document.activeElement;
  root.classList.add("is-open");
  root.setAttribute("aria-hidden", "false");
  input.value = "";
  activeIndex = 0;
  render();
  input.focus();
}

/** 关闭命令面板并归还焦点。 */
export function closePalette() {
  if (!isOpen()) return;
  root.classList.remove("is-open");
  root.setAttribute("aria-hidden", "true");
  if (restoreFocus && document.contains(restoreFocus)) restoreFocus.focus?.();
  restoreFocus = null;
}
