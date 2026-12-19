// 启动入口：注册路由、构建导航、接好顶栏/命令面板/主题，并拉取能力开关。

import { h, qs, replace, clear } from "./dom.js";
import { api, setToken, getToken, describeError, ApiError } from "./api.js";
import { store } from "./store.js";
import { registerRoute, allRoutes, navigate, onRoute, start } from "./router.js";
import { icon, hydrateIcons } from "./icons.js";
import { toast } from "./components/toast.js";
import { initPalette, registerCommands, openPalette } from "./components/palette.js";
import { openDialog, closeDialog, closeDrawer } from "./components/drawer.js";
import { badge } from "./components/badge.js";

const THEME_KEY = "dmsa.console.theme";
const GROUP_ORDER = ["记忆", "评测", "数据集", "训练", "运维"];

const ROUTES = [
  { path: "/overview", title: "概览", group: "记忆", icon: "overview", description: "库内规模、作用域分布与能力开关一览", load: () => import("./views/overview.js") },
  { path: "/memories", title: "记忆浏览", group: "记忆", icon: "memories", description: "按 scope、请求、槽位与符号筛选记忆切片，查看来源与血缘", load: () => import("./views/memories.js") },
  { path: "/memories/:chunkId", title: "切片详情", group: "记忆", icon: "memories", hidden: true, load: () => import("./views/memories.js") },
  { path: "/search", title: "检索实验室", group: "记忆", icon: "search", description: "对比稀疏 / 混合 / 时序检索，并解释每条命中的原因", load: () => import("./views/search.js") },
  { path: "/graph", title: "记忆图谱", group: "记忆", icon: "graph", description: "查看记忆条目之间的调用、支持与派生关系子图", load: () => import("./views/graph.js") },
  { path: "/governance", title: "治理与运维", group: "记忆", icon: "governance", description: "信任报告、冲突仲裁、遗忘恢复、合并迁移与索引维护", load: () => import("./views/governance.js") },
  { path: "/model-gateway", title: "模型网关", group: "运维", icon: "compare", description: "登记、测试模型并按功能分配", load: () => import("./views/gateway.js") },
  { path: "/audit", title: "操作审计", group: "运维", icon: "activity", description: "控制台全部变更操作的只追加审计流水", load: () => import("./views/audit.js") },
  { path: "/eval/runs", hidden: true, title: "评测运行", group: "评测", icon: "runs", description: "浏览本地评测产物与逐题明细（official_score 恒为 null）", load: () => import("./views/eval-runs.js") },
  { path: "/eval/runs/:runId", title: "运行详情", group: "评测", icon: "eval", hidden: true, load: () => import("./views/eval-detail.js") },
  { path: "/eval/compare", hidden: true, title: "运行对比", group: "评测", icon: "compare", description: "并排比较多次评测运行的关键指标与差异行", load: () => import("./views/eval-compare.js") },
  { path: "/eval/leaderboard", hidden: true, title: "指标榜单", group: "评测", icon: "chart", description: "跨运行汇聚的本地代理指标榜单，非官方成绩", load: () => import("./views/eval-leaderboard.js") },
  { path: "/eval/launch", title: "模板评测", group: "评测", hidden: true, load: () => import("./views/eval-launch.js") },
  { path: "/datasets", title: "数据集中心", group: "评测", icon: "datasets", load: () => import("./views/datasets.js") },
  { path: "/datasets/builder", title: "清单构建器", group: "数据集", icon: "builder", load: () => import("./views/dataset-builder.js") },
  { path: "/datasets/:datasetId", title: "数据集详情", group: "评测", hidden: true, load: () => import("./views/dataset-detail.js") },
  { path: "/systems", title: "记忆项目", group: "评测", icon: "memories", load: () => import("./views/systems.js") },
  { path: "/runs", title: "评测与观测", group: "评测", icon: "runs", load: () => import("./views/runs.js") },
  { path: "/runs/:experimentId", title: "观测详情", group: "评测", hidden: true, load: () => import("./views/run-detail.js") },
  { path: "/runs/:experimentId/compare", title: "对比报告", group: "评测", hidden: true, load: () => import("./views/run-compare.js") },
  { path: "/leaderboards", title: "指标榜单", group: "评测", icon: "chart", load: () => import("./views/leaderboards.js") },
  { path: "/training", title: "策略进化", group: "训练", icon: "policy", description: "查看 RSI 策略版本、事件流水与回放门禁证据", load: () => import("./views/training-policy.js") },
  { path: "/training/labeling", title: "标注工作台", group: "训练", icon: "labeling", description: "人工逐条确认相关证据并写入显式标签（回放门禁唯一信任来源）", load: () => import("./views/training-labeling.js") },
  { path: "/training/sandbox", title: "策略沙箱", group: "训练", icon: "sandbox", description: "以只读沙箱试算策略变体，不影响线上策略", load: () => import("./views/training-sandbox.js") },
];

function registerRoutes() {
  ROUTES.forEach((route) => registerRoute(route.path, route));
}

/* ---------- 主题 ---------- */
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // 忽略存储失败
  }
  store.set({ theme });
  const toggle = qs("#theme-toggle");
  if (toggle) {
    replace(toggle, icon(theme === "dark" ? "sun" : "moon", { size: 17 }));
    toggle.title = theme === "dark" ? "切换到浅色" : "切换到暗色";
  }
}

function initTheme() {
  let theme = "dark";
  try {
    theme = localStorage.getItem(THEME_KEY) || "dark";
  } catch {
    theme = "dark";
  }
  applyTheme(theme === "light" ? "light" : "dark");
}

/* ---------- 导航 ---------- */
function buildNav() {
  const nav = qs("#nav");
  if (!nav) return;
  clear(nav);
  for (const group of GROUP_ORDER) {
    const items = allRoutes().filter((route) => route.group === group && !route.hidden);
    if (!items.length) continue;
    nav.appendChild(h("div", { class: "nav-group-label" }, group));
    const container = h("div", { class: "nav-group" });
    items.forEach((route) => {
      container.appendChild(
        h(
          "a",
          {
            class: "nav-item",
            href: `#${route.path}`,
            dataset: { route: route.path },
            title: route.description || route.title,
          },
          h("span", { class: "nav-icon" }, icon(route.icon || "info", { size: 17 })),
          h("span", {}, route.title),
        ),
      );
    });
    nav.appendChild(container);
  }
}

function markActive(route) {
  const evaluation = route.group === "评测" && !route.path.startsWith("/eval/");
  document.body.classList.toggle("evaluation", evaluation);
  if (evaluation) qs("#sidebar")?.classList.remove("is-open");
  const currentPath = route.path.startsWith("/eval/") ? (route.path === "/eval/leaderboard" ? "/leaderboards" : "/runs") : route.path;
  document.querySelectorAll(".nav-item").forEach((node) => {
    const path = node.dataset.route || "";
    if (["/datasets", "/systems", "/runs", "/leaderboards"].includes(path)) {
      node.href = "#" + path + (evaluation && route.query.preview === "1" ? "?preview=1" : "");
    }
    node.classList.toggle("is-active", path === currentPath || (currentPath !== "/datasets/builder" && currentPath.startsWith(`${path}/`)));
  });
  const title = qs("#view-title");
  const crumb = qs("#view-crumb");
  if (title) title.textContent = route.title;
  if (crumb) crumb.textContent = route.group;
  document.title = `${route.title} · DMSA Console`;
}

/* ---------- 侧栏脚：能力开关 ---------- */
function renderFoot() {
  const foot = qs("#sidebar-foot");
  if (!foot) return;
  const caps = store.get().capabilities || {};
  const health = store.get().health;
  replace(
    foot,
    h("div", { class: "row-tight" },
      badge(caps.writes ? "写操作已开启" : "只读", { kind: caps.writes ? "warn" : "neutral" }),
      badge(caps.jobs ? "任务已开启" : "任务关闭", { kind: caps.jobs ? "warn" : "neutral" }),
      badge(caps.models ? "模型已开启" : "模型关闭", { kind: caps.models ? "warn" : "neutral" }),
    ),
    h("div", { class: "mono truncate", title: health?.database || "" }, health?.database ? health.database.split(/[\\/]/).pop() : "未连接"),
    h("div", {}, caps.token_required ? "需要访问令牌" : "未启用令牌"),
  );
}

/* ---------- 令牌 ---------- */
// 启动 URL 上的 ?token= 直接落到本地存储，并从地址栏抹掉（保留其余查询参数与 hash）。
function adoptTokenFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const token = (params.get("token") || "").trim();
  if (!token) return;
  setToken(token);
  params.delete("token");
  const query = params.toString();
  const url = `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`;
  window.history.replaceState(window.history.state, "", url);
}

function promptToken() {
  openDialog({
    title: "设置访问令牌",
    body: h(
      "div",
      { class: "stack" },
      h("p", { class: "muted" }, "控制台以 Bearer 令牌保护接口。令牌保存在浏览器本地存储中。"),
      h(
        "div",
        { class: "field" },
        h("label", { class: "field-label", for: "token-input" }, "令牌"),
        h("input", {
          class: "input mono",
          id: "token-input",
          type: "password",
          value: getToken(),
          placeholder: "粘贴 DMSA_CONSOLE_TOKEN",
          autocomplete: "off",
        }),
      ),
    ),
    footer: (close) => [
      h("button", { class: "btn btn-ghost", onclick: close }, "取消"),
      h(
        "button",
        {
          class: "btn btn-primary",
          onclick: () => {
            const value = qs("#token-input")?.value || "";
            setToken(value.trim());
            close();
            toast(value.trim() ? "令牌已保存" : "令牌已清除", { kind: "ok" });
            bootstrap();
          },
        },
        "保存",
      ),
    ],
  });
}

/* ---------- 命令面板 ---------- */
function buildCommands() {
  const commands = allRoutes()
    .filter((route) => !route.hidden)
    .map((route) => ({
      id: `go:${route.path}`,
      group: route.group,
      label: route.title,
      hint: route.path,
      run: () => navigate(route.path),
    }));
  commands.push(
    { id: "act:refresh", group: "操作", label: "刷新当前视图", hint: "R", run: () => window.dispatchEvent(new CustomEvent("console:refresh")) },
    { id: "act:theme", group: "操作", label: "切换深浅主题", hint: "T", run: () => applyTheme(store.get().theme === "dark" ? "light" : "dark") },
    { id: "act:token", group: "操作", label: "设置访问令牌", hint: "⌘K", run: promptToken },
    { id: "act:palette", group: "操作", label: "打开命令面板", hint: "Ctrl K", run: openPalette },
  );
  registerCommands(commands);
}

/* ---------- 顶栏 ---------- */
function wireTopbar() {
  qs("#menu-toggle")?.addEventListener("click", () => qs("#sidebar")?.classList.toggle("is-open"));
  qs("#theme-toggle")?.addEventListener("click", () =>
    applyTheme(store.get().theme === "dark" ? "light" : "dark"),
  );
  qs("#refresh")?.addEventListener("click", () =>
    window.dispatchEvent(new CustomEvent("console:refresh")),
  );
  qs("#cmd-trigger")?.addEventListener("click", openPalette);
  window.addEventListener("console:refresh", () => {
    window.location.hash = window.location.hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  window.addEventListener("keydown", (event) => {
    if (event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement) return;
    if (event.key === "r" && !event.metaKey && !event.ctrlKey) {
      window.dispatchEvent(new CustomEvent("console:refresh"));
    }
    if (event.key === "t" && !event.metaKey && !event.ctrlKey) {
      applyTheme(store.get().theme === "dark" ? "light" : "dark");
    }
  });
}

/* ---------- 启动 ---------- */
async function bootstrap() {
  try {
    const health = await api.get("/api/health");
    store.set({ health, capabilities: health.capabilities || {} });
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      promptToken();
    } else {
      toast(describeError(error), { kind: "bad" });
    }
  }
  renderFoot();
}

function reportUnexpected(error) {
  if (error?.name === "AbortError") return;
  toast(describeError(error), { kind: "bad" });
}

async function main() {
  adoptTokenFromUrl();
  initTheme();
  hydrateIcons();
  registerRoutes();
  buildNav();
  buildCommands();
  initPalette({ getCommands: () => [] });
  wireTopbar();
  onRoute((route) => {
    if (document.body.classList.contains("evaluation")) { closeDialog(); closeDrawer(); }
    markActive(route);
  });
  window.addEventListener("unhandledrejection", (event) => reportUnexpected(event.reason));
  window.addEventListener("error", (event) => reportUnexpected(event.error));
  store.subscribe(() => renderFoot());
  renderFoot();
  // 先取能力开关再渲染首屏，否则视图会按默认只读状态隐藏写操作与任务入口。
  await bootstrap();
  await start(qs("#outlet"), () => ({ api, store }));
}

main().catch((error) => {
  console.error(error);
  toast(describeError(error), { kind: "bad", timeout: 9000 });
});
