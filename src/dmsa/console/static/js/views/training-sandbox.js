// 策略沙箱视图：在已标注样本上只读回放候选策略并给出门禁结论；沙箱从不激活任何策略。

import { h, replace, qs, qsa } from "../dom.js";
import { api, abortScope } from "../api.js";
import { num, metricValue, shortId } from "../format.js";
import { panel, kv } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { jsonView } from "../components/json.js";
import { toast } from "../components/toast.js";
import { radarChart } from "../charts/radar.js";
import { icon } from "../icons.js";
import { loadScopeOptions, resolveScope, scopeField, syncQuery, errorAlert, warnAlert, infoAlert, noScopeState } from "./training-shared.js";

export const meta = { title: "策略沙箱", group: "训练", description: "只读回放候选策略并查看门禁结论" };

const BUDGET_FIELDS = ["max_chars", "max_tokens"];
const DEFAULT_TOP_K = 100;
const MAX_TOP_K = 200;
const METRIC_ROWS = [
  { key: "mean_recall", label: "平均召回" },
  { key: "mean_ndcg", label: "平均 NDCG" },
  { key: "tokens", label: "证据 token 总量" },
];

const clamp01 = (value) => Math.max(0, Math.min(1, Number(value) || 0));

function metricRows(metrics) {
  return METRIC_ROWS.map((row) => {
    const before = Number(metrics[`${row.key}_before`] ?? 0);
    const after = Number(metrics[`${row.key}_after`] ?? 0);
    const delta = after - before;
    return { ...row, before, after, delta, better: row.key === "tokens" ? delta <= 0 : delta >= 0 };
  });
}

function radarAxes(metrics) {
  const before = Number(metrics.tokens_before || 0);
  const after = Number(metrics.tokens_after || 0);
  return [
    { label: "召回", value: clamp01(metrics.mean_recall_after) },
    { label: "NDCG", value: clamp01(metrics.mean_ndcg_after) },
    { label: "token 效率", value: after > 0 ? Math.min(1, before / after) : 0 },
  ];
}

function verdictPanel(result) {
  const overrides = result.overrides || {};
  return panel({
    span: 12,
    title: "门禁结论",
    subtitle: `样本 ${num(result.cases)} 条 · top_k ${num(result.top_k)} · 报告摘要 ${shortId(result.report_hash, 16)}`,
    actions: badge(result.accepted ? "门禁通过" : "门禁拒绝", { kind: result.accepted ? "ok" : "bad" }),
    body: [
      warnAlert(
        "沙箱从不激活策略（activated: false）",
        "沙箱只做配对回放与门禁裁决：不写 rsi_active、不注册候选、不调用模型。要真正切换策略，只能走策略进化页的后台任务。",
      ),
      kv([
        ["基线版本", h("span", { class: "mono", title: result.baseline_version }, shortId(result.baseline_version, 16))],
        ["候选版本", h("span", { class: "mono", title: result.candidate_version }, shortId(result.candidate_version, 16))],
        ["已激活", String(result.activated)],
      ]),
      h(
        "div",
        { class: "tag-list" },
        Object.entries(overrides).map(([name, value]) => h("span", { class: "chip" }, `${name} → ${value}`)),
      ),
    ],
  });
}

function metricsPanel(metrics) {
  return panel({
    span: 7,
    title: "指标对比",
    subtitle: "召回与 NDCG 是检索代理指标，不代表编码成功率",
    flush: true,
    body: dataTable({
      dense: true,
      columns: [
        { key: "label", label: "指标", render: (row) => row.label },
        { key: "before", label: "基线", align: "right", render: (row) => metricValue(row.before) },
        { key: "after", label: "候选", align: "right", render: (row) => metricValue(row.after) },
        {
          key: "delta",
          label: "变化",
          align: "right",
          render: (row) => badge(`${row.delta > 0 ? "+" : ""}${metricValue(row.delta)}`, { kind: row.delta === 0 ? "neutral" : row.better ? "ok" : "bad", dot: false }),
        },
      ],
      rows: metricRows(metrics),
    }),
  });
}

function resultPanels(result) {
  const metrics = result.metrics || {};
  return [
    verdictPanel(result),
    metricsPanel(metrics),
    panel({
      span: 5,
      title: "归一化画像",
      subtitle: "各轴归一化到 0..1；token 效率 = 基线 token / 候选 token",
      body: [
        radarChart({ axes: radarAxes(metrics), size: 240 }),
        h("div", { class: "muted" }, "召回与 NDCG 取候选均值；token 效率越接近 1，说明候选没有多用预算。"),
      ],
    }),
    panel({
      span: 6,
      title: "候选策略",
      subtitle: "基线策略叠加本次改动后的完整字段",
      body: jsonView(result.policy || {}, { maxHeight: 360 }),
    }),
    panel({
      span: 6,
      title: "逐样本报告",
      subtitle: "配对回放的完整证据：before / after 命中、预算与哈希",
      body: jsonView(result.report || {}, { maxHeight: 360 }),
    }),
  ];
}

export async function render(ctx) {
  const scope = abortScope();
  const state = { scope: "", policy: null };
  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const toolbar = h("div", { class: "toolbar" });
  const formBody = h("div", { class: "stack" });
  const resultBox = h("div", { class: "bento" });
  root.append(head, toolbar, panel({ span: 12, title: "候选策略", subtitle: "留空表示沿用基线值；沙箱只读回放，不会激活", body: formBody }), resultBox);
  replace(formBody, skeleton({ rows: 4, height: 22 }));
  replace(resultBox, emptyState({ title: "还没有回放结果", hint: "填写至少一个改动字段后运行沙箱。" }));

  const options = await loadScopeOptions(scope.signal);
  state.scope = resolveScope(ctx.query, options);

  const fieldInput = (name, current) =>
    h(
      "div",
      { class: "field" },
      h("label", { class: "field-label", for: `ov-${name}` }, name),
      h("input", {
        class: "input num",
        id: `ov-${name}`,
        type: "number",
        step: "any",
        placeholder: String(current ?? ""),
        disabled: BUDGET_FIELDS.includes(name),
        dataset: { field: name },
      }),
    );

  const drawForm = () => {
    const policy = state.policy || {};
    const body = policy.policy || {};
    const fields = policy.fields || Object.keys(body);
    replace(
      formBody,
      infoAlert("回放预算固定", "max_chars 与 max_tokens 由基线策略固定：改动它们会让配对比较失去可比性，沙箱会直接拒绝。"),
      fields.length
        ? h("div", { class: "form-grid" }, fields.map((name) => fieldInput(name, body[name])))
        : emptyState({ title: "没有可改字段", hint: "策略字段缺失，无法构建候选策略。" }),
      h(
        "div",
        { class: "row" },
        h(
          "div",
          { class: "field", style: "max-width:160px" },
          h("label", { class: "field-label", for: "sandbox-top-k" }, "top_k"),
          h("input", { class: "input", id: "sandbox-top-k", type: "number", min: 1, max: MAX_TOP_K, value: DEFAULT_TOP_K }),
        ),
        h("button", { class: "btn btn-primary", onclick: run }, icon("play", { size: 15 }), "运行沙箱"),
        h("span", { class: "muted" }, "需要该 scope 已有标注样本；没有样本时后端会直接拒绝，而不是伪造样本。"),
      ),
    );
  };

  const loadPolicy = async () => {
    if (!state.scope) {
      replace(formBody, noScopeState());
      return;
    }
    replace(formBody, skeleton({ rows: 4, height: 22 }));
    try {
      state.policy = await api.get("/api/rsi/policy", { query: { scope: state.scope }, signal: scope.signal });
      drawForm();
    } catch (error) {
      replace(formBody, errorAlert(error));
    }
  };

  const collect = () => {
    const overrides = {};
    for (const node of qsa("input[data-field]", formBody)) {
      const raw = node.value.trim();
      if (!raw) continue;
      const value = Number(raw);
      if (!Number.isFinite(value)) return { error: `字段 ${node.dataset.field} 必须是数字` };
      overrides[node.dataset.field] = value;
    }
    return { overrides };
  };

  async function run() {
    if (!state.scope) return;
    const { overrides, error } = collect();
    if (error) {
      toast(error, { kind: "warn" });
      return;
    }
    if (!Object.keys(overrides).length) {
      toast("至少填写一个要改动的策略字段", { kind: "warn" });
      return;
    }
    const topK = Number(qs("#sandbox-top-k", formBody)?.value);
    if (!Number.isInteger(topK) || topK < 1 || topK > MAX_TOP_K) {
      toast(`top_k 必须是 1 到 ${MAX_TOP_K} 之间的整数`, { kind: "warn" });
      return;
    }
    replace(resultBox, skeleton({ rows: 6, height: 22 }));
    try {
      const result = await api.post(
        "/api/training/sandbox",
        { scope: state.scope, policy_overrides: overrides, top_k: topK },
        { signal: scope.signal },
      );
      replace(resultBox, ...resultPanels(result));
      toast(result.accepted ? "门禁通过（未激活）" : "门禁拒绝（未激活）", { kind: result.accepted ? "ok" : "warn" });
    } catch (error) {
      replace(resultBox, errorAlert(error));
    }
  }

  const drawToolbar = () =>
    replace(
      toolbar,
      scopeField(options, state.scope, (value) => {
        state.scope = value;
        syncQuery(ctx.path, { scope: value });
        replace(resultBox, emptyState({ title: "还没有回放结果", hint: "填写至少一个改动字段后运行沙箱。" }));
        drawToolbar();
        loadPolicy();
      }),
      h("button", { class: "btn", onclick: () => loadPolicy() }, icon("refresh", { size: 15 }), "刷新字段"),
      h("a", { class: "btn btn-ghost", href: `#/training?scope=${encodeURIComponent(state.scope)}` }, icon("policy", { size: 15 }), "返回策略进化"),
    );

  replace(
    head,
    h(
      "div",
      {},
      h("h1", {}, "策略沙箱"),
      h("p", { class: "lede" }, "在现有标注样本上回答「这个策略改动会不会被门禁接受」，并且永远不激活：结论只是证据，不是切换。"),
    ),
  );
  drawToolbar();
  await loadPolicy();
  return root;
}
