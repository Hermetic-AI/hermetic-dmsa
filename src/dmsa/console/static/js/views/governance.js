// 治理与运维视图：信任报告、有效性、写冲突仲裁，以及流程、合并迁移与运维分区入口。

import { h, replace, qs } from "../dom.js";
import { api, abortScope, describeError } from "../api.js";
import { num, percent, datetime, relative, shortId } from "../format.js";
import { panel, kv, sectionTitle } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge, statusBadge } from "../components/badge.js";
import { tabs } from "../components/tabs.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { openDrawer } from "../components/drawer.js";
import { jsonView } from "../components/json.js";
import { meter } from "../components/meter.js";
import { icon } from "../icons.js";
import { writeGuard, field, selectInput, rate, loadSection, confirmAction } from "./governance-shared.js";
import { proceduresSection, historySection, opsSection } from "./governance-ops.js";

export const meta = { title: "治理与运维", group: "记忆", description: "信任、有效性、冲突、流程、合并迁移与运维动作" };

const SECTIONS = [
  { id: "trust", label: "信任报告" },
  { id: "effectiveness", label: "有效性" },
  { id: "conflicts", label: "写冲突" },
  { id: "procedures", label: "流程卡" },
  { id: "history", label: "合并与迁移" },
  { id: "ops", label: "运维" },
];
const RESOLUTIONS = [
  { id: "keep_new", label: "保留新写入" },
  { id: "keep_rival", label: "保留既有写入" },
  { id: "keep_both", label: "两者并存" },
];
const STATUS_FILTERS = [
  { id: "", label: "全部状态" },
  { id: "open", label: "待仲裁" },
  { id: "resolved", label: "已仲裁" },
];
const MAX_TRUST_SCOPES = 6;
const trustKind = (value) => (value >= 0.5 ? "ok" : value >= 0.25 ? "warn" : "bad");

function scopeMeters(names, reports) {
  if (!names.length) return emptyState({ title: "没有 scope", hint: "空库。" });
  return h(
    "div",
    { class: "stack" },
    sectionTitle("各 scope 信任度", { hint: "由曝光、确认、反驳与验证计数推导，按整日半衰期衰减" }),
    names.map((name, index) => {
      const entries = reports[index].entries || [];
      const mean = entries.length ? entries.reduce((sum, item) => sum + Number(item.trust || 0), 0) / entries.length : 0;
      return h(
        "div",
        { class: "stack" },
        h("div", { class: "row-tight" }, h("span", { class: "chip" }, name), h("span", { class: "muted" }, `${num(entries.length)} 条 · 均值 ${percent(mean)}`)),
        meter(mean, { kind: trustKind(mean), showValue: true }),
      );
    }),
  );
}

function trustTable(report) {
  return h(
    "div",
    { class: "stack" },
    sectionTitle("条目信任明细", { hint: `${num(report.count)} 条` }),
    dataTable({
      dense: true,
      maxHeight: 480,
      rowKey: (row) => row.chunk_id,
      onRowClick: (row) => openDrawer({ title: "信任条目", subtitle: row.chunk_id, body: jsonView(row, { maxHeight: 480 }) }),
      columns: [
        { key: "chunk_id", label: "切片", render: (row) => h("span", { class: "cell-id" }, shortId(row.chunk_id, 14)) },
        { key: "trust", label: "信任度", render: (row) => meter(row.trust, { kind: trustKind(row.trust), showValue: true }) },
        { key: "retrieved", label: "曝光", align: "right", render: (row) => num(row.retrieved) },
        { key: "confirmed", label: "确认", align: "right", render: (row) => num(row.confirmed) },
        { key: "contradicted", label: "反驳", align: "right", render: (row) => num(row.contradicted) },
        { key: "verified", label: "验证", align: "right", render: (row) => num(row.verified) },
        { key: "evicted", label: "状态", render: (row) => (row.evicted ? badge("已淘汰", { kind: "warn", dot: false }) : badge("在用", { kind: "ok", dot: false })) },
        { key: "last_used", label: "最近使用", render: (row) => (row.last_used ? relative(row.last_used) : "—") },
      ],
      rows: report.entries || [],
      empty: emptyState({ title: "没有条目", hint: "该 scope 还没有信任统计。" }),
    }),
  );
}

/** 信任报告：各 scope 信任度计量与条目明细。 */
async function trustSection({ state, signal, body }) {
  await loadSection(body, async () => {
    // facets 的 scope_counts 是 {name, count} 列表：请求必须发送名称字符串，
    // 直接把对象塞进查询串会变成 "[object Object]"。
    const names = state.scopes.slice(0, MAX_TRUST_SCOPES).map((item) => item.name);
    const reports = await Promise.all(names.map((name) => api.get("/api/governance/trust", { query: { scope: name, repo: state.repo }, signal })));
    const index = names.indexOf(state.scope);
    const current = index >= 0 ? reports[index] : await api.get("/api/governance/trust", { query: { scope: state.scope, repo: state.repo }, signal });
    return h("div", { class: "stack" }, scopeMeters(names, reports), trustTable(current));
  });
}

/** 有效性度量：没有真实样本时各项如实留空。 */
async function effectivenessSection({ state, signal, body }) {
  await loadSection(body, async () => {
    const data = await api.get("/api/governance/effectiveness", { query: { scope: state.scope }, signal });
    const samples = data.samples || [];
    return h(
      "div",
      { class: "stack" },
      h("div", { class: "alert alert-info" }, h("div", {}, data.observation || "—")),
      kv([
        ["带反馈轨迹", num(data.labeled_traces)],
        ["标注召回率", rate(data.label_recall)],
        ["命中精确率", rate(data.hit_precision)],
        ["任务样本", num(data.task_total)],
        ["已送达 / 成功", `${num(data.delivered_total)} / ${num(data.delivered_success)}（${rate(data.delivered_pass_rate)}）`],
        ["未送达 / 成功", `${num(data.undelivered_total)} / ${num(data.undelivered_success)}（${rate(data.undelivered_pass_rate)}）`],
        ["未标注任务", num(data.unlabeled_total)],
      ]),
      sectionTitle("任务样本", { hint: `${num(samples.length)} 条` }),
      dataTable({
        dense: true,
        maxHeight: 420,
        rowKey: (row) => `${row.task_id}:${row.trace_id}`,
        columns: [
          { key: "task_id", label: "任务", render: (row) => row.task_id },
          { key: "group", label: "分组", render: (row) => badge(row.group, { kind: row.group === "delivered" ? "ok" : row.group === "undelivered" ? "warn" : "neutral", dot: false }) },
          { key: "outcome", label: "结果", render: (row) => row.outcome },
          { key: "confirmed_delivered", label: "确认送达", align: "right", render: (row) => num(row.confirmed_delivered) },
          { key: "trace_id", label: "轨迹", render: (row) => h("span", { class: "cell-id" }, shortId(row.trace_id, 14)) },
        ],
        rows: samples,
        empty: emptyState({ title: "没有任务样本", hint: "记录任务结果与反馈后这里会出现有效性对比。" }),
      }),
    );
  });
}

/** 写冲突列表：状态筛选、详情抽屉与仲裁动作。 */
async function conflictsSection({ state, signal, writeSignal, body, reload }) {
  await loadSection(body, async () => {
    const data = await api.get("/api/conflicts", { query: { scope: state.scope, repo: state.repo, status: state.conflictStatus, limit: 50 }, signal });
    const rows = data.conflicts || [];
    const guard = writeGuard();
    const resolve = (row) =>
      confirmAction({
        title: "仲裁写冲突",
        description: `冲突 ${shortId(row.id, 12)} · 相似度 ${percent(row.similarity)} · 新写入 ${row.author || "未署名"} / 既有 ${row.rival_author || "未署名"}`,
        fields: [field("c-resolution", "仲裁结论", selectInput("c-resolution", RESOLUTIONS))],
        confirmLabel: "提交仲裁",
        path: "/api/conflicts/resolve",
        payload: () => ({ scope: state.scope, repo: state.repo, conflict_id: row.id, resolution: qs("#c-resolution")?.value || "" }),
        signal: writeSignal,
        success: (result) => (result.applied ? "仲裁已生效，信任计数已更新" : "该冲突此前已仲裁，未重复记账"),
        done: reload,
      });
    const openConflict = (row) =>
      openDrawer({
        title: "写冲突详情",
        subtitle: row.id,
        body: h(
          "div",
          { class: "stack" },
          kv([
            ["冲突 ID", h("span", { class: "mono" }, row.id)],
            ["状态 / 结论", `${row.status} / ${row.resolution || "—"}`],
            ["相似度", percent(row.similarity)],
            ["作者", `${row.author || "未署名"} / ${row.rival_author || "未署名"}`],
            ["创建", `${datetime(row.created_at)}（${relative(row.created_at)}）`],
            ["仲裁时间", row.resolved_at ? datetime(row.resolved_at) : "—"],
          ]),
          sectionTitle("原始记录"),
          jsonView(row, { maxHeight: 420 }),
        ),
        footer: (close) => [
          h("a", { class: "btn", href: `#/memories/${encodeURIComponent(row.chunk_id)}` }, "新写入"),
          h("a", { class: "btn", href: `#/memories/${encodeURIComponent(row.rival_chunk_id)}` }, "既有写入"),
          h("button", { class: "btn btn-primary", onclick: close }, "关闭"),
        ],
      });
    const open = rows.filter((row) => row.status === "open");
    return h(
      "div",
      { class: "stack" },
      tabs({ items: STATUS_FILTERS, active: state.conflictStatus, onChange: (id) => { state.conflictStatus = id; reload(); } }),
      guard,
      guard || !open.length
        ? null
        : h("div", { class: "row-tight" }, open.map((row) => h("button", { class: "btn btn-sm", onclick: () => resolve(row) }, icon("scale", { size: 14 }), `仲裁 ${shortId(row.id, 8)}`))),
      dataTable({
        dense: true,
        maxHeight: 480,
        rowKey: (row) => row.id,
        onRowClick: openConflict,
        columns: [
          { key: "id", label: "冲突", render: (row) => h("span", { class: "cell-id" }, shortId(row.id, 12)) },
          { key: "status", label: "状态", render: (row) => statusBadge(row.status) },
          { key: "similarity", label: "相似度", align: "right", render: (row) => percent(row.similarity) },
          { key: "authors", label: "作者", render: (row) => `${row.author || "未署名"} / ${row.rival_author || "未署名"}` },
          { key: "created_at", label: "创建", render: (row) => h("span", { title: datetime(row.created_at) }, relative(row.created_at)) },
          { key: "actions", label: "", className: "col-actions", render: (row) => h("button", { class: "btn btn-sm btn-ghost", onclick: (event) => { event.stopPropagation(); openConflict(row); } }, "详情") },
        ],
        rows,
        empty: emptyState({ title: "没有写冲突", hint: "团队作用域里出现跨作者近似重复写入时才会登记冲突。" }),
      }),
    );
  });
}

const LOADERS = { trust: trustSection, effectiveness: effectivenessSection, conflicts: conflictsSection, procedures: proceduresSection, history: historySection, ops: opsSection };

export async function render(ctx) {
  const scope = abortScope();
  const state = { section: "trust", scope: "", repo: "", conflictStatus: "", scopes: [] };
  let facetError = "";
  let inputs = {};
  let pending = null;

  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const formPanel = h("div", {});
  const tabBar = h("div", {});
  const sectionBody = h("div", { class: "panel-body" });
  root.append(head, formPanel, panel({ span: 12, title: "治理分区", subtitle: "所有写入口都由 --allow-writes 控制", actions: tabBar, body: sectionBody }));

  replace(formPanel, skeleton({ rows: 2, height: 28 }));
  try {
    state.scopes = (await api.get("/api/facets", { signal: scope.signal })).scope_counts || [];
    state.scope = state.scopes[0]?.name || "";
  } catch (error) {
    facetError = describeError(error);
  }

  const readForm = () => {
    state.scope = inputs["g-scope"].value;
    state.repo = inputs["g-repo"].value.trim();
  };

  const drawForm = () => {
    inputs = {
      "g-scope": h(
        "select",
        { class: "select", id: "g-scope" },
        state.scopes.map((item) => h("option", { value: item.name, selected: item.name === state.scope }, `${item.name} · ${num(item.count)}`)),
      ),
      "g-repo": h("input", { class: "input", id: "g-repo", value: state.repo, placeholder: "仓库子域（可选）" }),
    };
    replace(
      formPanel,
      panel({
        span: 12,
        title: "作用域",
        subtitle: "信任、有效性、冲突、流程、合并与迁移都按 scope 过滤；scope 为必填",
        body: [
          h("div", { class: "form-grid" }, field("g-scope", "scope", inputs["g-scope"]), field("g-repo", "repo", inputs["g-repo"])),
          h("div", { class: "row" }, h("button", { class: "btn btn-primary", onclick: () => { readForm(); drawSection(); } }, icon("check", { size: 15 }), "应用")),
          facetError ? h("div", { class: "alert alert-bad" }, h("div", {}, facetError)) : null,
        ],
      }),
    );
  };

  const drawSection = () => {
    replace(tabBar, tabs({ items: SECTIONS, active: state.section, onChange: (id) => { state.section = id; drawSection(); } }));
    if (!state.scope) {
      replace(sectionBody, emptyState({ title: "没有可用 scope", hint: "写入记忆后这里会出现治理数据。" }));
      return;
    }
    if (pending) pending.abort();
    pending = abortScope();
    LOADERS[state.section]({ state, signal: pending.signal, writeSignal: scope.signal, body: sectionBody, reload: drawSection });
  };

  replace(head,
    h("div", {}, h("h1", {}, "治理与运维"), h("p", { class: "lede" }, "信任与有效性只读可查；仲裁、沉淀、合并、迁移与运维动作属于写操作，未开启时不会出现在界面上。")),
    h("div", { class: "actions" }, h("button", { class: "btn", onclick: () => ctx.refresh() }, icon("refresh", { size: 15 }), "刷新")));

  drawForm();
  drawSection();
  return root;
}
