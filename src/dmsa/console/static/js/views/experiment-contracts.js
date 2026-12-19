import { api } from "../api.js";
import { h } from "../dom.js";
import { badge } from "../components/badge.js";
import { icon } from "../icons.js";

const path = (name, id) => "/api/" + name + "/" + encodeURIComponent(id);
export const experimentPath = (id) => path("experiments", id);

/** @param {AbortSignal} signal @returns {import("../experiment").Client} */
export function client(signal) {
  const get = (url, query = {}) => api.get(url, { signal, query });
  const post = (url, data = {}) => api.post(url, data, { signal });
  const ds = (id) => path("datasets", id),
    sys = (id) => path("systems", id);
  return {
    datasets: () => get("/api/datasets"),
    register: (data) => post("/api/datasets", data),
    checkDataset: (data) => post("/api/datasets/check", data),
    importDataset: (data) => post("/api/datasets/import", data),
    dataset: (id) => get(ds(id)),
    preview: (id) => get(ds(id) + "/preview"),
    samples: (id, offset, q) => get(ds(id) + "/samples", { offset, q }),
    sample: (id, position) => get(ds(id) + "/samples/" + position),
    split: (id, data) => post(ds(id) + "/splits", data),
    health: (top) => get("/api/systems/health", { top_k: JSON.stringify(top) }),
    checks: (data) => post("/api/systems/checks", data),
    systems: () => get("/api/systems"),
    save: (id, data) => (id ? api.patch(sys(id), data, { signal }) : post("/api/systems", data)),
    remove: (id) => api.del(sys(id), { signal }),
    probe: (id) => post(sys(id) + "/dry-run"),
    list: () => get("/api/experiments"),
    launch: (data) => post("/api/experiments", data),
    detail: (id) => get(experimentPath(id)),
    action: (id, action) => post(experimentPath(id) + "/" + action),
    compare: (id, group = false) =>
      get(experimentPath(id) + "/compare", {
        group_by: group ? "category" : "",
      }),
    cases: (id, query) => get(experimentPath(id) + "/cases", query),
  };
}
export const field = (label, control, hint) =>
  h(
    "label",
    { class: "field" },
    h("span", { class: "field-label" }, label),
    control,
    hint ? h("small", { class: "muted" }, hint) : null,
  );
export const input = (value = "", attrs = {}) => h("input", { class: "input", value, ...attrs });
export const integer = (value, min, max) =>
  input(value, { type: "number", required: true, min, max, step: 1 });
export const option = (value, label, selected = false) => h("option", { value, selected }, label);
export const button = (label, onclick, primary = false, attrs = {}) =>
  h(
    "button",
    {
      class: "btn" + (primary ? " btn-primary" : ""),
      type: "button",
      onclick,
      ...attrs,
    },
    label,
  );
export const link = (label, href) => h("a", { class: "btn", href: "#" + href }, label);
export const stateBadge = (status) => badge(localStatus(status), { kind: statusTone(status) });
export const failure = (error, fallback) =>
  h("div", { class: "alert alert-bad", role: "alert" }, errorMessage(error, fallback));
export const head = (title, subtitle, ...actions) =>
  h(
    "div",
    { class: "page-head" },
    h("div", {}, h("h1", {}, title), h("p", { class: "lede" }, subtitle)),
    h("div", { class: "actions" }, actions),
  );
export const plus = (label) => [icon("plus", { size: 15 }), label];
export const proxy = () => h("span", { class: "official-badge" }, "official_score: null · 本地代理指标");
export const active = (status) => ["queued", "running", "pending"].includes(status);
export const runSystemName = (run) => run.system_snapshot?.name || run.system_id;
export const utc = (value) =>
  value ? new Date(value.includes("T") ? value : value.replace(" ", "T") + "Z").getTime() : NaN;
export const dateText = (value) =>
  Number.isFinite(utc(value)) ? new Date(utc(value)).toLocaleString() : "—";
export const score = (value) => (Number.isFinite(value) ? (value * 100).toFixed(1) + "%" : "—");
export const textOf = (value) => (typeof value === "string" ? value : JSON.stringify(value ?? null, null, 2));
export const code = (value) => h("pre", { class: "code xp-code" }, textOf(value));
export const asList = (value) => (Array.isArray(value) ? value : []);
export const datasetList = (data) => asList(data?.registered);

// 仅预览使用标签页缓存，真实状态来自服务。
const checks = new Map();
export function health(system) {
  if (system.health && "ready" in system.health)
    return system.health.ready ? "ready" : system.health.last?.ok === false ? "failed" : "unchecked";
  const check = checks.get(system.id);
  if (check?.snapshot === JSON.stringify(system)) return check.status;
  if (system.demo_health === "preview_ready") return "ready";
  if (system.demo_health === "preview_failed") return "failed";
  return system.status || system.health?.status || "unchecked";
}
export const ready = (system) => ["ready", "ok", "healthy", "passed"].includes(health(system));
export function markHealth(system, ok) {
  checks.set(system.id, {
    snapshot: JSON.stringify(system),
    status: ok ? "ready" : "failed",
  });
}
export const resetHealth = (id) => checks.delete(id);
export const localStatus = (status, fallback = "待检查") => {
  const value = String(status || "").toLowerCase();
  const labels = {
    unchecked: "待测试",
    ready: "就绪",
    healthy: "健康",
    ok: "健康",
    passed: "通过",
    pass: "通过",
    success: "成功",
    succeeded: "已完成",
    queued: "排队中",
    running: "运行中",
    partial_failed: "部分失败",
    completed: "已完成",
    failed: "失败",
    error: "异常",
    unavailable: "不可用",
    pending: "等待中",
    cancelled: "已取消",
    canceled: "已取消",
  };
  return labels[value] || (status ? String(status) : fallback);
};
export const statusTone = (status) => {
  const value = String(status || "").toLowerCase();
  if (["ready", "healthy", "ok", "passed", "pass", "success", "succeeded", "completed"].includes(value))
    return "ok";
  if (["failed", "error", "unavailable", "partial_failed"].includes(value)) return "bad";
  if (["running", "queued", "pending", "active"].includes(value)) return "info";
  if (["cancelled", "canceled"].includes(value)) return "warn";
  return "neutral";
};

export function errorMessage(error, fallback = "请求失败，请检查服务后重试。") {
  if (error?.name === "AbortError") return "请求已取消。";
  if (Number(error?.status) === 401) return "本地控制台连接需要重新认证。";
  if (Number(error?.status) === 403) return "此操作所需的本地功能尚未启用，请确认控制台能力配置。";
  if (Number(error?.status) === 404) return "评测服务尚未开放此接口。";
  if (Number(error?.status) === 503) return "评测服务暂不可用，请检查对应服务状态。";
  const message = String(error?.message || "");
  if (/not enough samples/i.test(message)) return "可用样本少于请求数量，请调低数量。";
  if (/duplicate split/i.test(message)) return "请检查切片名或样本 ID 是否重复。";
  if (/models? capability/i.test(message)) return "统一模型配置所需的本地功能尚未启用。";
  if (/unknown|not found/i.test(message)) return "找不到对应的数据集、记忆项目或评测任务。";
  if (/JSONPath|field_mapping|case_id|sessions|record|category/.test(message))
    return "样本解析失败，请检查数据格式和字段映射。";
  if (/dataset root/.test(message)) return "找不到 JSON 或 JSONL 文件，请检查本地路径。";
  if (/namespace/.test(message)) return "每步请求必须包含 {{namespace}}。";
  if (/env:|credential|header/.test(message)) return "请检查请求头，鉴权需使用 env:NAME 引用。";
  if (/endpoint|base_url/.test(message)) return "请检查服务地址、方法和端点路径。";
  if (
    error instanceof Error &&
    !("status" in error) &&
    error.name === "Error" &&
    /[\u4e00-\u9fa5]/.test(message)
  )
    return message;
  return fallback;
}
export const encodeId = encodeURIComponent;
export const systemName = (x) => x.name || x.id;
export const systemList = (data) => asList(data.items);

export const isPreviewMode = (ctx) => ctx.query?.preview === "1";
export function target(ctx, path) {
  return path + (isPreviewMode(ctx) ? (path.includes("?") ? "&" : "?") + "preview=1" : "");
}
export function previewBanner(ctx, route) {
  return isPreviewMode(ctx)
    ? h(
        "div",
        { class: "xp-demo-banner" },
        h("strong", {}, "交互预览"),
        "仅使用浏览器内的模拟数据，成绩不代表真实表现。",
        link("退出预览", route),
      )
    : link("查看示例", route + "?preview=1");
}
