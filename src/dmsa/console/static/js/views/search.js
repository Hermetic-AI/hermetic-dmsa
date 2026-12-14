// 检索实验室视图：稀疏、混合、时序回看、召回解释与 RSI 活动策略检索。

import { h, replace } from "../dom.js";
import { api, abortScope, describeError } from "../api.js";
import { num, duration, shortId, truncate } from "../format.js";
import { panel, kv, sectionTitle } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { tabs } from "../components/tabs.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { openDrawer } from "../components/drawer.js";
import { jsonView } from "../components/json.js";
import { toast } from "../components/toast.js";
import { barChart } from "../charts/bar.js";
import { icon } from "../icons.js";

export const meta = { title: "检索实验室", group: "记忆", description: "稀疏、混合、时序回看、召回解释与 RSI 检索" };

const MODES = [
  { id: "sparse", label: "稀疏" },
  { id: "hybrid", label: "混合" },
  { id: "as-of", label: "时序回看" },
  { id: "explain", label: "召回解释" },
  { id: "rsi", label: "RSI" },
];
const ENDPOINTS = {
  sparse: "/api/search/sparse",
  hybrid: "/api/search/hybrid",
  "as-of": "/api/search/as-of",
  explain: "/api/search/explain",
  rsi: "/api/search/rsi",
};
const HINTS = {
  sparse: "词面稀疏检索：关闭稠密通道，只看词项、路径与符号命中。",
  hybrid: "稠密混合检索：返回通道贡献、跨通道一致数与重排增量。",
  "as-of": "时序回看：按写入序号或写入时刻复现当时可见的记忆。",
  explain: "召回解释：逐轮列出查询、补充词项、候选数与每条证据的命中通道。",
  rsi: "RSI 活动策略检索：返回命中证据与可提交反馈的轨迹 ID。",
};
const KIND_BADGE = { bug_fix: "bad", feature_enhancement: "info" };
const MAX_ENRICH = 10;
const LATENCY_KEYS = ["elapsed_ms", "latency_ms", "took_ms", "search_ms"];

const byId = (list) => new Map((list || []).map((item) => [item.id, item]));
const hitsOf = (payload, mode) => (mode === "explain" ? payload.items || [] : payload.hits || []);

function hitRows(hits, details, items) {
  return hits.map((hit, index) => {
    const detail = details.get(hit.id);
    return {
      id: hit.id,
      rank: index + 1,
      score: hit.score,
      scope: detail?.scope || "",
      kind: detail?.kind || "",
      channels: hit.channels || items.get(hit.id)?.channels || [],
      snippet: hit.content || detail?.text || hit.reason || "",
      raw: hit,
    };
  });
}

function summary(payload, mode, elapsed) {
  const asOf = payload.as_of || {};
  const latency = LATENCY_KEYS.map((key) => payload[key]).find((value) => Number.isFinite(Number(value)));
  const pairs = [
    ["模式", MODES.find((item) => item.id === mode)?.label || mode],
    ["scope / repo", `${payload.scope || "—"} / ${payload.repo || "—"}`],
    ["命中", num(hitsOf(payload, mode).length)],
    ["耗时", duration(elapsed)],
  ];
  if (latency !== undefined) pairs.push(["后端耗时", duration(latency)]);
  if (mode === "hybrid") pairs.push(["稠密通道", payload.dense_available ? "可用" : "不可用"], ["通道", (payload.channels || []).join("、") || "—"]);
  if (mode === "as-of") pairs.push(["查询坐标", `revision=${asOf.revision ?? "—"} · timestamp=${asOf.timestamp ?? "—"}`], ["当前 revision", num(payload.scope_revision)]);
  if (mode === "explain") pairs.push(["跳数", num(payload.hops)]);
  if (mode === "rsi") pairs.push(["轨迹 ID", h("span", { class: "mono" }, payload.trace_id || "—")], ["策略版本", h("span", { class: "mono" }, payload.policy_version || "—")]);
  return kv(pairs);
}

function explainBlocks(payload) {
  const rounds = payload.rounds || [];
  return [
    sectionTitle("召回轮次", { hint: `共 ${num(rounds.length)} 轮 · 逐轮查询、补充词项与候选数` }),
    rounds.length
      ? barChart({ data: rounds.map((round) => ({ label: `第 ${round.index} 轮`, value: round.candidates })), height: 180, format: (value) => num(value) })
      : emptyState({ title: "没有轮次记录", hint: "该查询没有触发迭代召回。" }),
    sectionTitle("轮次与逐条解释"),
    jsonView({ rounds, items: payload.items || [] }, { maxHeight: 360 }),
  ];
}

export async function render(ctx) {
  const scope = abortScope();
  const state = {
    mode: MODES.some((item) => item.id === ctx.query.mode) ? ctx.query.mode : "sparse",
    query: ctx.query.q || "",
    scope: ctx.query.scope || "",
    repo: "",
    topK: 5,
    hops: 1,
    revision: "",
    timestamp: "",
    taskId: "",
    dense: false,
  };
  let scopes = [];
  let facetError = "";
  let inputs = {};

  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const formPanel = h("div", {});
  const modeBar = h("div", {});
  const resultBody = h("div", { class: "panel-body" });
  root.append(head, formPanel, panel({ span: 12, title: "检索结果", subtitle: "点击命中行查看切片全文与原始载荷", flush: true, body: resultBody }));

  replace(formPanel, skeleton({ rows: 3, height: 28 }));
  try {
    scopes = (await api.get("/api/facets", { signal: scope.signal })).scope_counts || [];
  } catch (error) {
    facetError = describeError(error);
  }

  const field = (id, label, node) => {
    inputs[id] = node;
    return h("div", { class: "field" }, h("label", { class: "field-label", for: id }, label), node);
  };
  const idle = (mode) => replace(resultBody, emptyState({ title: "尚未检索", hint: HINTS[mode] }));

  const readForm = () => {
    state.query = inputs["s-query"].value.trim();
    state.scope = inputs["s-scope"].value;
    state.repo = inputs["s-repo"].value.trim();
    state.topK = Math.min(100, Math.max(1, Number(inputs["s-topk"].value) || 5));
    state.hops = Number(inputs["s-hops"]?.value) || 1;
    state.revision = inputs["s-revision"]?.value.trim() || "";
    state.timestamp = inputs["s-timestamp"]?.value.trim() || "";
    state.taskId = inputs["s-task"]?.value.trim() || "";
    state.dense = Boolean(inputs["s-dense"]?.checked);
  };

  const buildBody = () => {
    const body = { query: state.query, repo: state.repo, top_k: state.topK };
    if (state.scope) body.scope = state.scope;
    if (state.mode === "explain") body.hops = state.hops;
    if (state.mode === "as-of") {
      if (state.revision) body.as_of_revision = Number(state.revision);
      if (state.timestamp) body.as_of_timestamp = Number(state.timestamp);
    }
    if (state.mode === "rsi") {
      body.dense = state.dense;
      if (state.taskId) body.task_id = state.taskId;
    }
    return body;
  };

  const validate = () => {
    if (!state.query) return "查询不能为空";
    if (state.mode === "as-of" && !state.revision && !state.timestamp) return "时序回看需要 as_of_revision 或 as_of_timestamp";
    return "";
  };

  const enrich = async (hits) => {
    const ids = hits.slice(0, MAX_ENRICH).map((hit) => hit.id).filter(Boolean);
    const loaded = await Promise.all(ids.map((id) => api.get(`/api/memories/${encodeURIComponent(id)}`, { signal: scope.signal }).catch((error) => {
      if (error?.name === "AbortError") throw error;
      return null;
    })));
    const details = new Map();
    ids.forEach((id, index) => { if (loaded[index]) details.set(id, loaded[index]); });
    return details;
  };

  const openHit = async (row) => {
    openDrawer({ title: `命中 #${row.rank}`, subtitle: row.id, body: skeleton({ rows: 6, height: 18 }) });
    try {
      const detail = await api.get(`/api/memories/${encodeURIComponent(row.id)}`, { signal: scope.signal });
      openDrawer({
        title: `命中 #${row.rank}`,
        subtitle: `${detail.scope} · ${detail.request_id}`,
        body: h(
          "div",
          { class: "stack" },
          kv([
            ["切片 ID", h("span", { class: "mono" }, detail.id)],
            ["类型 / 结果", `${detail.kind} / ${detail.outcome}`],
            ["请求 / 会话 / revision", `${detail.request_id} / ${detail.session_id} / ${detail.revision ?? "—"}`],
            ["路径", (detail.paths || []).join(" ") || "—"],
            ["符号", (detail.symbols || []).join(" ") || "—"],
          ]),
          sectionTitle("切片正文"),
          h("pre", { class: "code" }, detail.text),
          sectionTitle("原始命中载荷"),
          jsonView(row.raw, { maxHeight: 320 }),
        ),
        footer: (close) => [
          h("button", { class: "btn btn-ghost", onclick: () => { navigator.clipboard?.writeText(row.id); toast("已复制切片 ID", { kind: "ok" }); } }, "复制 ID"),
          h("a", { class: "btn", href: `#/memories/${encodeURIComponent(row.id)}` }, "在记忆浏览中打开"),
          h("button", { class: "btn btn-primary", onclick: close }, "关闭"),
        ],
      });
    } catch (error) {
      openDrawer({ title: `命中 #${row.rank}`, subtitle: row.id, body: h("div", { class: "alert alert-bad" }, describeError(error)) });
    }
  };

  const hitsTable = (rows) =>
    dataTable({
      dense: true,
      maxHeight: 480,
      rowKey: (row) => row.id,
      onRowClick: (row) => openHit(row),
      columns: [
        { key: "rank", label: "#", render: (row) => row.rank },
        { key: "score", label: "分数", align: "right", render: (row) => num(row.score, 6) },
        { key: "scope", label: "scope", render: (row) => (row.scope ? h("span", { class: "chip" }, row.scope) : "—") },
        { key: "kind", label: "类型", render: (row) => (row.kind ? badge(row.kind, { kind: KIND_BADGE[row.kind] || "neutral", dot: false }) : "—") },
        { key: "channels", label: "通道", render: (row) => (row.channels.length ? h("div", { class: "tag-list" }, row.channels.map((name) => h("span", { class: "chip" }, name))) : "—") },
        { key: "snippet", label: "摘要", render: (row) => h("span", { class: "truncate", style: "max-width:360px;display:inline-block", title: row.snippet }, truncate(row.snippet, 110)) },
        { key: "actions", label: "", className: "col-actions", render: (row) => h("button", { class: "btn btn-sm btn-ghost", onclick: (event) => { event.stopPropagation(); openHit(row); } }, "详情") },
      ],
      rows,
      empty: emptyState({ title: "没有命中", hint: "换一种说法，或放宽 scope 与 top_k。" }),
    });

  const drawResults = (payload, hits, details, elapsed) => {
    const blocks = [summary(payload, state.mode, elapsed)];
    if (state.mode === "rsi" && payload.trace_id) {
      blocks.push(h("div", { class: "row-tight" },
        badge(`trace ${shortId(payload.trace_id, 12)}`, { kind: "accent" }),
        h("button", { class: "btn btn-sm btn-ghost", onclick: () => { navigator.clipboard?.writeText(payload.trace_id); toast("已复制轨迹 ID", { kind: "ok" }); } }, "复制轨迹 ID"),
        h("a", { class: "link", href: "#/training/labeling" }, "前往标注工作台提交反馈 →"),
      ));
    }
    if (state.mode === "explain") blocks.push(...explainBlocks(payload));
    blocks.push(hitsTable(hitRows(hits, details, byId(payload.items))), sectionTitle("原始响应"), jsonView(payload, { maxHeight: 360 }));
    replace(resultBody, blocks);
  };

  const run = async () => {
    readForm();
    const problem = validate();
    if (problem) {
      toast(problem, { kind: "warn" });
      return;
    }
    replace(resultBody, skeleton({ rows: 6, height: 22 }));
    const started = performance.now();
    try {
      const payload = await api.post(ENDPOINTS[state.mode], buildBody(), { signal: scope.signal });
      const elapsed = performance.now() - started;
      const hits = hitsOf(payload, state.mode);
      drawResults(payload, hits, await enrich(hits), elapsed);
    } catch (error) {
      replace(resultBody, h("div", { class: "alert alert-bad" }, h("div", {}, describeError(error))));
    }
  };

  const drawForm = () => {
    inputs = {};
    const fields = [
      field("s-query", "查询", h("input", { class: "input", id: "s-query", value: state.query, placeholder: "缺陷现象、符号、路径或自然语言描述" })),
      field(
        "s-scope",
        "scope",
        h(
          "select",
          { class: "select", id: "s-scope" },
          h("option", { value: "", selected: state.scope === "" }, "自动（仅单 scope 库）"),
          scopes.map((item) => h("option", { value: item.name, selected: item.name === state.scope }, `${item.name} · ${num(item.count)}`)),
        ),
      ),
      field("s-repo", "repo", h("input", { class: "input", id: "s-repo", value: state.repo, placeholder: "仓库子域（可选）" })),
      field("s-topk", "top_k", h("input", { class: "input", id: "s-topk", type: "number", min: 1, max: 100, value: state.topK })),
    ];
    if (state.mode === "explain") {
      fields.push(field("s-hops", "hops", h("select", { class: "select", id: "s-hops" }, [1, 2, 3].map((value) => h("option", { value, selected: value === state.hops }, `${value} 跳`)))));
    }
    if (state.mode === "as-of") {
      fields.push(
        field("s-revision", "as_of_revision", h("input", { class: "input", id: "s-revision", type: "number", min: 0, value: state.revision, placeholder: "写入序号" })),
        field("s-timestamp", "as_of_timestamp", h("input", { class: "input", id: "s-timestamp", type: "number", min: 0, value: state.timestamp, placeholder: "Unix 秒（可选）" })),
      );
    }
    if (state.mode === "rsi") {
      fields.push(
        field("s-task", "task_id", h("input", { class: "input", id: "s-task", value: state.taskId, placeholder: "任务 ID（可选）" })),
        h("label", { class: "check" }, (inputs["s-dense"] = h("input", { type: "checkbox", id: "s-dense", checked: state.dense })), "启用稠密通道"),
      );
    }
    replace(modeBar, tabs({ items: MODES, active: state.mode, onChange: (id) => { state.mode = id; drawForm(); idle(id); } }));
    replace(
      formPanel,
      panel({
        span: 12,
        title: "检索条件",
        subtitle: HINTS[state.mode],
        actions: modeBar,
        body: [
          h("div", { class: "form-grid" }, fields),
          h(
            "div",
            { class: "row" },
            h("button", { class: "btn btn-primary", onclick: () => run() }, icon("search", { size: 15 }), "检索"),
          ),
          facetError ? h("div", { class: "alert alert-bad" }, h("div", {}, facetError)) : null,
        ],
      }),
    );
  };

  replace(head,
    h("div", {}, h("h1", {}, "检索实验室"), h("p", { class: "lede" }, "同一查询在五种检索模式下对比：稀疏、稠密混合、时序回看、召回解释与 RSI 活动策略。")),
    h("div", { class: "actions" }, h("button", { class: "btn", onclick: () => ctx.refresh() }, icon("refresh", { size: 15 }), "刷新")));

  drawForm();
  idle(state.mode);
  if (state.query) await run();
  return root;
}
