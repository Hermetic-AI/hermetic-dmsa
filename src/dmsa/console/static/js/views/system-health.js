// 共享后端状态。页面销毁只停止订阅，测试不随页面取消。
import { h, replace } from "../dom.js";
import { canJob } from "../store.js";
import { button, option, ready, errorMessage } from "./experiment-contracts.js";
import { toast } from "../components/toast.js";
import { badge } from "../components/badge.js";
import { openDrawer } from "../components/drawer.js";

const key = "dmsa.health.interval";
const intervals = [0, 30, 60, 300];
function seconds() {
  const n = Number(localStorage.getItem(key) ?? 60);
  return intervals.includes(n) ? n : 60;
}
const states = {
  online: "在线",
  local: "资源可用",
  unsupported: "仅完整测试",
  offline: "离线",
  unstable: "不稳定 · 待复查",
  credential: "缺少凭据",
  denied: "凭据被拒",
  missing_model: "缺少模型",
  missing_runtime: "缺少运行依赖",
  disabled: "模型权限未开启",
  invalid: "配置异常",
  timeout: "连接超时",
  unknown: "检查未完成",
};
const stages = { connect: "正在初始化", ingest: "正在写入", search: "正在检索", reset: "正在清理" };
const date = (t) => (t ? new Date(t * 1000).toLocaleString() : "—");
const age = (t) => Math.max(0, Math.floor(Date.now() / 1000 - t));
export const busy = (s) => ["running", "queued"].includes(s.health?.state);
export function statusText(s) {
  const a = s.health || {};
  if (busy(s))
    return a.state === "queued" ? "排队中" : (stages[a.stage] || "正在测试") + " · " + age(a.started) + " 秒";
  if (a.last?.ok && a.ready) return a.last.hits ? "已就绪" : "可评测 · 召回为空";
  if (a.light && !["online", "local", "unsupported"].includes(a.light.state))
    return states[a.light.state] || "待复查";
  if (a.last) return a.state === "interrupted" ? "已中断" : "测试失败";
  return a.changed ? "配置变更 · 待验证" : "待完整测试";
}
function detail(s) {
  const a = s.health || {},
    last = a.last;
  return h(
    "div",
    { class: "stack" },
    h("strong", {}, statusText(s)),
    h("div", {}, "轻量检查 · " + (states[a.light?.state] || "尚未检查") + " · " + date(a.light?.at)),
    busy(s) ? h("p", { class: "muted" }, "可以离开页面。测试会在后台继续。") : null,
    a.passed_at ? h("div", {}, "最近通过 · " + date(a.passed_at)) : null,
    last ? h("div", {}, "最近完整测试 · " + date(last.at) + " · " + (last.elapsed_ms ?? "—") + " ms") : null,
    ...(last?.steps || []).map((x) =>
      h(
        "div",
        { class: "dry-run-step " + (x.ok ? "is-ok" : "is-bad") },
        h("strong", {}, x.ok ? "通过" : "失败"),
        x.step + " · " + Math.round(x.elapsed_ms) + " ms",
      ),
    ),
    last?.error ? h("div", { class: "alert alert-bad" }, last.error) : null,
    last?.ok
      ? h(
          "div",
          {},
          last.hits ? "召回 " + last.hits + " 条记忆" : "测试流程通过，但没有召回记忆。仍可参加评测。",
        )
      : null,
  );
}

export function monitor(api, signal, entries, update, alive) {
  let timer,
    next = 0,
    running = false,
    again = false,
    pending = false,
    stopped = false,
    seq = 0;
  const note = h("small", { class: "muted", "aria-live": "polite" });
  const recent = new Map();
  function stop() {
    stopped = true;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", resume);
    signal.removeEventListener("abort", stop);
  }
  const resume = () => {
    if (!document.hidden) {
      next = 0;
      tick();
    }
  };
  document.addEventListener("visibilitychange", resume);
  signal.addEventListener("abort", stop, { once: true });
  const fail = (e) => {
    if (!signal.aborted) note.textContent = errorMessage(e, "同步失败，已保留上次状态");
  };
  async function send(list, kind, interval = 0) {
    if (!list.length) return;
    await api.checks({ kind, interval, ids: list.map((x) => x.system.id), top_k: tops(list) });
  }
  function tops(list) {
    return Object.fromEntries(
      list.filter((x) => x.topK?.checkValidity()).map((x) => [x.system.id, Number(x.topK.value)]),
    );
  }
  async function tick(force = false) {
    if (stopped || signal.aborted || !alive()) return stop();
    if (running) {
      again = true;
      return;
    }
    clearTimeout(timer);
    if (document.hidden && !force) return;
    running = true;
    let delay = 10000;
    const list = entries(),
      marker = ++seq;
    try {
      const period = seconds();
      if (canJob() && (force || (period && Date.now() >= next))) {
        next = Date.now() + period * 1000;
        await send(list, "light", force ? 0 : period);
      }
      const top = tops(list);
      const data = await api.health(top);
      if (
        stopped ||
        signal.aborted ||
        marker !== seq ||
        JSON.stringify(tops(entries())) !== JSON.stringify(top)
      )
        return;
      let retry = false;
      for (const { system: s } of list) {
        const a = data.items[s.id] ?? {};
        if (recent.has(s.id) && a.last?.id === recent.get(s.id)) {
          toast(s.name + " · " + statusText({ health: a }), { kind: a.last.ok ? "success" : "error" });
          recent.delete(s.id);
        }
        s.health = a;
        if (busy(s)) recent.set(s.id, a.id);
        if (a.light?.state === "unstable") retry = true;
      }
      note.textContent = (data.pending ? "轻检中" : "已同步") + " · " + new Date().toLocaleTimeString();
      update();
      // 按完成时间安排下轮，避免刚好撞上后端冷却时间而漏掉一轮。
      if (period && pending && !data.pending) next = Date.now() + period * 1000;
      pending = data.pending;
      if (retry && period && !data.pending) next = Math.min(next, Date.now() + 5000);
      delay =
        data.pending || list.some((x) => busy(x.system))
          ? 2000
          : period
            ? Math.max(1000, Math.min(15000, next - Date.now()))
            : 15000;
    } catch (e) {
      fail(e);
    } finally {
      running = false;
      if (!stopped) timer = setTimeout(() => tick(), again ? 0 : delay);
      again = false;
    }
  }
  async function verify(list) {
    const todo = list.filter((x) => !busy(x.system));
    if (!todo.length || !canJob()) return;
    try {
      await send(todo, "full");
      toast("已提交 " + todo.length + " 项后台测试，可离开页面。");
      await tick();
    } catch (e) {
      fail(e);
      toast(note.textContent, { kind: "error" });
    }
  }
  return {
    note,
    tick,
    verify,
    stop,
    change() {
      seq++;
      next = 0;
      tick();
    },
  };
}

export function controls(api, signal, items) {
  const chosen = new Set(),
    cells = new Map();
  const summary = h("div", { class: "row-tight" });
  const wrapper = h("div", { class: "stack" });
  let filter = "全部",
    drawer = null;
  const filters = new Map();
  for (const name of ["全部", "可评测", "检测中", "待验证", "需处理"]) {
    const control = button(name, () => {
      filter = name;
      paint();
    });
    filters.set(name, control);
    summary.append(control);
  }
  const m = monitor(
    api,
    signal,
    () => items().map((system) => ({ system })),
    paint,
    () => true,
  );
  const select = h(
    "select",
    {
      class: "select",
      "aria-label": "自动轻检间隔",
      onchange: () => {
        localStorage.setItem(key, select.value);
        m.change();
      },
    },
    ...intervals.map((n) =>
      option(String(n), n ? (n === 300 ? "5 分钟" : n + " 秒") : "关闭", seconds() === n),
    ),
  );
  const all = h("input", {
    type: "checkbox",
    "aria-label": "全选可见项目",
    onchange: () => {
      for (const [id, x] of cells)
        if (!x.box.closest("tr")?.hidden) all.checked ? chosen.add(id) : chosen.delete(id);
      paint();
    },
  });
  const batch = button(
    "完整测试",
    () => {
      const todo = items().filter((x) => chosen.has(x.id) && !busy(x));
      if (
        todo.length &&
        window.confirm(
          "将依次测试 " +
            todo.length +
            " 个项目，可能调用模型并写入临时记忆。完成后清理。\n" +
            todo.map((x) => x.name).join("、"),
        )
      )
        m.verify(todo.map((system) => ({ system })));
    },
    true,
  );
  const actions = h(
    "div",
    { class: "row-tight" },
    h("label", {}, all, " 全选可见"),
    batch,
    button("立即轻检", () => m.tick(true)),
    h("label", { class: "row-tight" }, "自动轻检", select),
  );
  wrapper.append(summary, h("div", { class: "row-tight" }, canJob() ? actions : null, m.note));
  function cell(s) {
    const box = h("input", {
      type: "checkbox",
      "aria-label": "选择 " + s.name,
      onchange: () => {
        box.checked ? chosen.add(s.id) : chosen.delete(s.id);
        paint();
      },
    });
    const state = h("div", {}),
      last = h("small", { class: "dim" });
    const info = button("详情", () => {
      const node = h("div", {});
      drawer = { id: s.id, node };
      replace(node, detail(s));
      openDrawer({ title: s.name + " · 连接检查", body: node });
    });
    info.className = "btn btn-sm";
    cells.set(s.id, { box, state, last });
    return h("div", {}, h("div", { class: "row-tight" }, canJob() ? box : null, state, info), last);
  }
  function paint() {
    const counts = Object.fromEntries(Array.from(filters.keys(), (name) => [name, 0]));
    let visible = 0,
      checked = 0;
    for (const s of items()) {
      const c = cells.get(s.id);
      if (!c) continue;
      const a = s.health || {},
        l = a.light,
        t = a.last;
      const category = busy(s)
        ? "检测中"
        : ready(s)
          ? "可评测"
          : t || (l && !["local", "online", "unsupported"].includes(l.state))
            ? "需处理"
            : "待验证";
      counts[category]++;
      counts["全部"]++;
      const tr = c.box.closest("tr") || c.state.closest("tr");
      if (tr) {
        tr.hidden = filter !== "全部" && category !== filter;
        if (!tr.hidden) {
          visible++;
          if (chosen.has(s.id)) checked++;
        }
        const trigger = tr.querySelector("[data-check]");
        if (trigger) trigger.disabled = busy(s);
      }
      c.box.checked = chosen.has(s.id);
      const kind =
        category === "需处理" ? "bad" : category === "可评测" ? (t?.hits ? "ok" : "warn") : "neutral";
      replace(c.state, badge(statusText(s), { kind }));
      c.last.textContent =
        (states[l?.state] || "未轻检") +
        " · " +
        (t
          ? (t.ok ? "通过 " : "失败 ") + date(t.at) + (t.ok && age(t.at) > 86400 ? " · 建议复测" : "")
          : "未完整测试");
      c.last.title = "最近轻检 " + date(l?.at);
      if (drawer?.id === s.id && drawer.node.isConnected) replace(drawer.node, detail(s));
    }
    all.checked = visible > 0 && checked === visible;
    all.indeterminate = checked > 0 && checked < visible;
    const n = items().filter((s) => chosen.has(s.id) && !busy(s)).length;
    batch.disabled = !n;
    batch.textContent = "完整测试所选 (" + n + ")";
    for (const [name, count] of Object.entries(counts)) {
      const control = filters.get(name);
      const label = name + " " + count;
      if (control.textContent !== label) control.textContent = label;
      control.classList.toggle("btn-primary", name === filter);
      control.setAttribute("aria-pressed", String(name === filter));
    }
  }
  return { wrapper, cell, paint, monitor: m, reset: () => cells.clear() };
}
