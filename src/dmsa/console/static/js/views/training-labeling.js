// 标注工作台视图：轨迹/样本列表、命中证据详情与显式标签写入。相关证据必须人工逐条勾选。

import { h, replace, qs, qsa } from "../dom.js";
import { api, abortScope, describeError } from "../api.js";
import { num, relative, datetime, truncate } from "../format.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { tabs } from "../components/tabs.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { toast } from "../components/toast.js";
import { icon } from "../icons.js";
import { canWrite } from "../store.js";
import {
  kindLabel,
  outcomeLabel,
  loadScopeOptions,
  resolveScope,
  scopeField,
  syncQuery,
  errorAlert,
  noScopeState,
} from "./training-shared.js";
import { PICK_HINT, detailNodes, resultNodes } from "./training-labeling-detail.js";

export const meta = { title: "标注工作台", group: "训练", description: "人工确认相关证据并写入显式标签" };

// 分页完全交给后端：/api/rsi/traces 与 /api/training/cases 都按 page / page_size 返回 items/total/page/pages。
const PAGE_SIZE = 20;
const SOURCES = [
  { id: "traces", label: "检索轨迹" },
  { id: "cases", label: "回放样本" },
];
const LABEL_FILTERS = [
  { id: "", label: "全部" },
  { id: "0", label: "未标注" },
  { id: "1", label: "已标注" },
];

function listColumns(source) {
  const columns = [
    { key: "created_at", label: "时间", render: (row) => h("span", { title: datetime(row.created_at) }, relative(row.created_at)) },
    { key: "query", label: "查询", render: (row) => h("span", { class: "truncate", style: "max-width:300px;display:inline-block", title: row.query }, truncate(row.query, 80)) },
    { key: "hits", label: "命中", align: "right", render: (row) => num((row.hits || []).length) },
    {
      key: "labeled",
      label: "标签",
      render: (row) =>
        row.labeled
          ? badge(`${outcomeLabel(row.outcome)} · ${kindLabel(row.kind)}`, { kind: row.outcome === "success" ? "ok" : "warn", dot: false })
          : badge("未标注", { kind: "neutral", dot: false }),
    },
  ];
  if (source === "cases") {
    columns.push({ key: "replay_ready", label: "回放", render: (row) => badge(row.replay_ready ? "可回放" : "缺证据", { kind: row.replay_ready ? "ok" : "bad", dot: false }) });
  }
  return columns;
}

export async function render(ctx) {
  const scope = abortScope();
  const state = { scope: "", source: "traces", labeled: "", page: 1, pages: 1, total: 0, items: [], note: "", traceId: "" };
  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const toolbar = h("div", { class: "toolbar" });
  const listBody = h("div", { class: "panel-body" });
  const pager = h("div", { class: "row" });
  const detailBody = h("div", { class: "stack" });
  const resultBox = h("div", { class: "stack" });
  const bento = h("div", { class: "bento" });
  root.append(head, toolbar, bento);
  bento.append(
    panel({ span: 7, title: "轨迹与样本", subtitle: "标注状态来自 rsi_feedback；点击行查看证据", flush: true, body: listBody, foot: pager }),
    panel({ span: 5, title: "证据与标签", subtitle: "相关证据必须人工逐条勾选，系统不会代填", body: detailBody }),
  );
  replace(listBody, skeleton({ rows: 6, height: 22 }));
  replace(detailBody, emptyState(PICK_HINT));

  const options = await loadScopeOptions(scope.signal);
  state.scope = resolveScope(ctx.query, options);

  const drawList = () =>
    replace(
      listBody,
      dataTable({
        dense: true,
        maxHeight: 480,
        rowKey: (row) => row.trace_id,
        selectedKey: state.traceId,
        onRowClick: (row) => selectTrace(row.trace_id),
        columns: listColumns(state.source),
        rows: state.items,
        empty: emptyState({
          title: "没有匹配的记录",
          hint: state.source === "traces" ? "放宽标注筛选，或先产生检索轨迹。" : "该 scope 还没有已标注样本。",
        }),
      }),
    );

  const drawPager = () =>
    replace(
      pager,
      h("span", { class: "muted" }, `共 ${num(state.total)} 条 · 第 ${state.page} / ${state.pages} 页 · 每页 ${num(PAGE_SIZE)} 条`),
      state.note ? h("span", { class: "muted" }, state.note) : null,
      h("span", { class: "push" }),
      h("button", { class: "btn btn-sm", disabled: state.page <= 1, onclick: () => { state.page -= 1; fetchList(); } }, "上一页"),
      h("button", { class: "btn btn-sm", disabled: state.page >= state.pages, onclick: () => { state.page += 1; fetchList(); } }, "下一页"),
    );

  const fetchList = async () => {
    if (!state.scope) {
      replace(listBody, noScopeState());
      return;
    }
    replace(listBody, skeleton({ rows: 6, height: 22 }));
    try {
      if (state.source === "traces") {
        const data = await api.get("/api/rsi/traces", {
          query: { scope: state.scope, labeled: state.labeled, page: state.page, page_size: PAGE_SIZE },
          signal: scope.signal,
        });
        state.items = data.items || [];
        state.total = Number(data.total ?? state.items.length);
        state.pages = Math.max(1, Number(data.pages) || 1);
        state.page = Math.max(1, Number(data.page) || state.page);
        state.note = data.available === false ? "rsi_traces 表不存在：该库还没有检索轨迹。" : "";
      } else {
        const data = await api.get("/api/training/cases", { query: { scope: state.scope, limit: 200, page: state.page, page_size: PAGE_SIZE }, signal: scope.signal });
        state.items = data.items || [];
        state.total = data.total || 0;
        state.pages = data.pages || 1;
        state.page = Number(data.page) || state.page;
        state.note = data.available === false ? "闭环表缺失：无法列出标注样本。" : `可回放样本 ${num(data.replay_ready || 0)} 条`;
      }
      if (!state.items.length && state.total > 0 && state.page > state.pages) {
        state.page = state.pages;
        await fetchList();
        return;
      }
      drawList();
      drawPager();
    } catch (error) {
      replace(listBody, errorAlert(error));
    }
  };

  const submit = async () => {
    if (!canWrite() || !state.traceId) return;
    const relevant = qsa("input[data-evidence]:checked", detailBody).map((node) => node.dataset.evidence);
    const outcome = qs("#label-outcome", detailBody)?.value || "";
    const kind = qs("#label-kind", detailBody)?.value || "";
    const labeledBy = (qs("#labeled-by", detailBody)?.value || "").trim();
    if (!relevant.length) {
      toast("必须逐条勾选相关证据 ID", { kind: "warn" });
      return;
    }
    if (!outcome || !kind || !labeledBy) {
      toast("请选择任务结果与失败类型，并填写标注人", { kind: "warn" });
      return;
    }
    try {
      const result = await api.post(
        "/api/training/labels",
        { scope: state.scope, trace_id: state.traceId, outcome, kind, relevant_ids: relevant, labeled_by: labeledBy },
        { signal: scope.signal },
      );
      const attribution = result.attribution || {};
      toast(
        `标签${result.stored ? "已写入" : "与已有标签一致（未新增）"}：标注人 ${result.labeled_by}，确认 ${num((attribution.confirmed || []).length)} 条，反驳 ${num((attribution.contradicted || []).length)} 条`,
        { kind: result.stored ? "ok" : "info" },
      );
      replace(resultBox, resultNodes(result));
      await fetchList();
      await selectTrace(state.traceId);
    } catch (error) {
      toast(describeError(error), { kind: "bad" });
    }
  };

  const drawDetail = (detail) => replace(detailBody, detailNodes({ detail, resultBox, onSubmit: submit }));

  const selectTrace = async (traceId) => {
    state.traceId = traceId;
    syncQuery(ctx.path, { scope: state.scope, trace_id: traceId });
    drawList();
    replace(detailBody, skeleton({ rows: 6, height: 18 }));
    try {
      const detail = await api.get(`/api/rsi/traces/${encodeURIComponent(traceId)}`, { query: { scope: state.scope }, signal: scope.signal });
      drawDetail(detail);
    } catch (error) {
      replace(detailBody, errorAlert(error));
    }
  };

  const drawToolbar = () =>
    replace(
      toolbar,
      scopeField(options, state.scope, (value) => {
        state.scope = value;
        state.page = 1;
        state.traceId = "";
        syncQuery(ctx.path, { scope: value, trace_id: "" });
        replace(detailBody, emptyState(PICK_HINT));
        drawToolbar();
        fetchList();
      }),
      tabs({
        items: SOURCES,
        active: state.source,
        onChange: (id) => {
          state.source = id;
          state.page = 1;
          drawToolbar();
          fetchList();
        },
      }),
      state.source === "traces"
        ? tabs({
            items: LABEL_FILTERS,
            active: state.labeled,
            onChange: (id) => {
              state.labeled = id;
              state.page = 1;
              drawToolbar();
              fetchList();
            },
          })
        : null,
      h("button", { class: "btn", onclick: () => fetchList() }, icon("refresh", { size: 15 }), "刷新"),
    );

  replace(
    head,
    h(
      "div",
      {},
      h("h1", {}, "标注工作台"),
      h("p", { class: "lede" }, "回放门禁只相信人工确认的证据：勾选相关证据 ID、选择任务结果与失败类型、填写标注人后写入标签。"),
    ),
  );
  drawToolbar();
  await fetchList();
  // 深链（运行详情「送入标注」）：?scope=&trace_id= 直接选中该轨迹，即使它不在当前页。
  const wanted = String(ctx.query.trace_id || "");
  if (wanted && state.scope) await selectTrace(wanted);
  return root;
}
