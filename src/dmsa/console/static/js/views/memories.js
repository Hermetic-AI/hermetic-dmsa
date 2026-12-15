// 记忆浏览视图：多维筛选、分页表格、切片详情抽屉、导出与导入。

import { h, replace, clear, qs } from "../dom.js";
import { api, abortScope, describeError } from "../api.js";
import { num, datetime, relative, truncate, shortId } from "../format.js";
import { panel, kv } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { openDrawer, openDialog } from "../components/drawer.js";
import { jsonView } from "../components/json.js";
import { toast } from "../components/toast.js";
import { icon } from "../icons.js";
import { canWrite } from "../store.js";

export const meta = { title: "记忆浏览", group: "记忆", description: "筛选、导出与切片详情" };

const KINDS = [
  { id: "", label: "全部类型" },
  { id: "bug_fix", label: "缺陷修复" },
  { id: "feature_enhancement", label: "功能增强" },
  { id: "unknown", label: "未分类" },
];
const FACETS = [
  { id: "", label: "全部槽位" },
  { id: "has_symptom", label: "含症状" },
  { id: "has_cause", label: "含根因" },
  { id: "has_action", label: "含动作" },
  { id: "has_failed", label: "含失败尝试" },
  { id: "has_validation", label: "含验证" },
  { id: "has_condition", label: "含前置条件" },
];
const SORTS = [
  { id: "newest", label: "最新优先" },
  { id: "oldest", label: "最早优先" },
  { id: "scope", label: "按 scope" },
  { id: "relevance", label: "按相关度" },
];
const TEXT_FIELDS = [
  ["q", "全文关键词"],
  ["scope", "scope"],
  ["request", "请求 ID"],
  ["session", "会话 ID"],
  ["path", "路径片段"],
  ["symbol", "符号片段"],
  ["embedding", "向量指纹"],
  ["revision", "revision"],
];
const SELECT_FIELDS = [
  ["kind", "记忆类型", KINDS],
  ["facet", "经验槽位", FACETS],
  ["sort", "排序", SORTS],
  ["role", "角色", [{ id: "", label: "全部角色" }]],
  ["outcome", "结果", [{ id: "", label: "全部结果" }]],
  ["vector", "向量", [{ id: "", label: "不限" }, { id: "yes", label: "已有向量" }, { id: "no", label: "无向量" }]],
];

const kindLabel = (kind) => KINDS.find((item) => item.id === kind)?.label || kind || "—";
const kindBadge = (kind) =>
  badge(kindLabel(kind), { kind: kind === "bug_fix" ? "bad" : kind === "feature_enhancement" ? "info" : "neutral", dot: false });

function download(filename, text, mime = "application/json") {
  const blob = new Blob([text], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const link = h("a", { href: url, download: filename });
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function toCsv(records) {
  const columns = ["id", "scope", "request_id", "session_id", "role", "outcome", "kind", "timestamp", "text"];
  const escape = (value) => `"${String(value ?? "").replace(/"/g, '""')}"`;
  return [columns.join(","), ...records.map((row) => columns.map((key) => escape(row[key])).join(","))].join("\n");
}

export async function render(ctx) {
  const scope = abortScope();
  const state = {
    filters: { sort: "newest", ...ctx.query },
    page: Number(ctx.query.page || 1),
    records: [],
    total: 0,
    pages: 1,
  };
  delete state.filters.page;

  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const filterPanel = h("div", {});
  const tableBody = h("div", { class: "panel-body" });
  const pager = h("div", { class: "row" });
  root.append(head, filterPanel, panel({ span: 12, title: "记忆切片", flush: true, body: tableBody, foot: pager }));

  const query = () => ({ ...state.filters, page: state.page });
  const fetchPage = async () => {
    replace(tableBody, skeleton({ rows: 6, height: 22 }));
    try {
      const data = await api.get("/api/memories", { query: query(), signal: scope.signal });
      state.records = data.records || [];
      state.total = data.total || 0;
      state.pages = data.pages || 1;
      drawTable();
      drawPager();
    } catch (error) {
      replace(tableBody, h("div", { class: "alert alert-bad" }, h("div", {}, describeError(error))));
    }
  };

  const drawTable = () => {
    replace(
      tableBody,
      dataTable({
        dense: true,
        maxHeight: 560,
        rowKey: (row) => row.id,
        onRowClick: (row) => openDetail(row.id),
        columns: [
          { key: "timestamp", label: "时间", render: (row) => h("span", { title: datetime(row.timestamp) }, relative(row.timestamp)) },
          { key: "scope", label: "scope", render: (row) => h("span", { class: "chip" }, row.scope) },
          { key: "kind", label: "类型", render: (row) => kindBadge(row.kind) },
          { key: "request_id", label: "请求", render: (row) => h("span", { class: "cell-id" }, shortId(row.request_id, 16)) },
          { key: "role", label: "角色", render: (row) => row.role },
          { key: "vector", label: "向量", render: (row) => (row.has_vector ? badge(`${row.vector_dimension}d`, { kind: "ok", dot: false }) : badge("无", { kind: "neutral", dot: false })) },
          { key: "text", label: "摘要", render: (row) => h("span", { class: "truncate", style: "max-width:420px;display:inline-block", title: row.text }, truncate(row.text, 110)) },
          { key: "actions", label: "", className: "col-actions", render: (row) => h("button", { class: "btn btn-sm btn-ghost", onclick: (event) => { event.stopPropagation(); openDetail(row.id); } }, "详情") },
        ],
        rows: state.records,
        empty: emptyState({ title: "没有匹配的记忆", hint: "放宽筛选条件，或先写入记忆。" }),
      }),
    );
  };

  const drawPager = () => {
    replace(
      pager,
      h("span", { class: "muted" }, `共 ${num(state.total)} 条 · 第 ${state.page} / ${state.pages} 页`),
      h("span", { class: "push" }),
      h("button", { class: "btn btn-sm", disabled: state.page <= 1, onclick: () => { state.page -= 1; fetchPage(); } }, "上一页"),
      h("button", { class: "btn btn-sm", disabled: state.page >= state.pages, onclick: () => { state.page += 1; fetchPage(); } }, "下一页"),
    );
  };

  const openDetail = async (chunkId) => {
    openDrawer({ title: "切片详情", subtitle: chunkId, body: skeleton({ rows: 6, height: 18 }) });
    try {
      const detail = await api.get(`/api/memories/${encodeURIComponent(chunkId)}`, { signal: scope.signal });
      openDrawer({
        title: "切片详情",
        subtitle: `${detail.scope} · ${detail.request_id}`,
        body: detailBody(detail),
        footer: (close) => [
          h("button", { class: "btn btn-ghost", onclick: () => { navigator.clipboard?.writeText(detail.id); toast("已复制切片 ID", { kind: "ok" }); } }, "复制 ID"),
          h("a", { class: "btn", href: `#/search?q=${encodeURIComponent(truncate(detail.text, 60))}&scope=${encodeURIComponent(detail.scope)}` }, "在检索实验室打开"),
          h("button", { class: "btn btn-primary", onclick: close }, "关闭"),
        ],
      });
    } catch (error) {
      openDrawer({ title: "切片详情", subtitle: chunkId, body: h("div", { class: "alert alert-bad" }, describeError(error)) });
    }
  };

  const exportAll = async (format) => {
    try {
      const data = await api.get("/api/memories", { query: { ...state.filters, all: 1 }, signal: scope.signal });
      const records = data.records || [];
      if (format === "csv") download("dmsa-memories.csv", toCsv(records), "text/csv");
      else download("dmsa-memories.json", JSON.stringify(records, null, 2));
      toast(`已导出 ${num(records.length)} 条记录`, { kind: "ok" });
    } catch (error) {
      toast(describeError(error), { kind: "bad" });
    }
  };

  const importDialog = () => {
    openDialog({
      title: "导入记忆",
      body: h(
        "div",
        { class: "stack" },
        h("p", { class: "muted" }, "支持 JSON 数组或 JSONL（每行一条）。字段：scope、request_id、session_id、content，可选 repo、author。单次最多 500 条。"),
        h("textarea", { class: "textarea", id: "import-text", placeholder: '[{"scope":"repo","request_id":"r1","session_id":"s1","content":"Bug: ...\\nRoot cause: ...\\nFix: ...\\npytest: 3 passed"}]' }),
      ),
      footer: (close) => [
        h("button", { class: "btn btn-ghost", onclick: close }, "取消"),
        h(
          "button",
          {
            class: "btn btn-primary",
            onclick: async () => {
              const raw = qs("#import-text")?.value || "";
              let body;
              try {
                const parsed = JSON.parse(raw);
                body = { records: Array.isArray(parsed) ? parsed : [parsed] };
              } catch {
                body = { jsonl: raw };
              }
              try {
                const result = await api.post("/api/memories/import", body);
                close();
                toast(`导入完成：${num(result.imported)} 条成功，${num(result.skipped)} 条跳过`, { kind: "ok" });
                fetchPage();
              } catch (error) {
                toast(describeError(error), { kind: "bad" });
              }
            },
          },
          "导入",
        ),
      ],
    });
  };

  const createDialog = () => {
    openDialog({
      title: "新建切片",
      body: h(
        "div",
        { class: "stack" },
        h("p", { class: "muted" }, "写入一条经验并回报写入门控判定：正文建议包含症状 / 根因 / 修法 / 验证；幂等键重复时不会重复入库。"),
        h("div", { class: "form-grid" },
          h("div", { class: "field" }, h("label", { class: "field-label", for: "create-scope" }, "scope（user#repo 或 user_id）"), h("input", { class: "input", id: "create-scope", value: state.filters.scope || "", placeholder: "例如 lyzsniper#repo-a" })),
          h("div", { class: "field" }, h("label", { class: "field-label", for: "create-request" }, "request_id（幂等键）"), h("input", { class: "input", id: "create-request", placeholder: "例如 req-2026-01" })),
          h("div", { class: "field" }, h("label", { class: "field-label", for: "create-session" }, "session_id"), h("input", { class: "input", id: "create-session", placeholder: "会话 ID" })),
          h("div", { class: "field" }, h("label", { class: "field-label", for: "create-author" }, "author（可选）"), h("input", { class: "input", id: "create-author", placeholder: "留空表示控制台手工录入" })),
        ),
        h("div", { class: "field" }, h("label", { class: "field-label", for: "create-content" }, "正文"), h("textarea", { class: "textarea", id: "create-content", placeholder: "Bug: ...\nRoot cause: ...\nFix: ...\npytest: 3 passed" })),
      ),
      footer: (close) => [
        h("button", { class: "btn btn-ghost", onclick: close }, "取消"),
        h(
          "button",
          {
            class: "btn btn-primary",
            onclick: async () => {
              const scope = (qs("#create-scope")?.value || "").trim();
              const requestId = (qs("#create-request")?.value || "").trim();
              const sessionId = (qs("#create-session")?.value || "").trim();
              const content = qs("#create-content")?.value || "";
              const author = (qs("#create-author")?.value || "").trim();
              if (!scope) return toast("scope 不能为空", { kind: "warn" });
              if (!requestId) return toast("request_id 不能为空", { kind: "warn" });
              if (!sessionId) return toast("session_id 不能为空", { kind: "warn" });
              if (!content.trim()) return toast("正文不能为空", { kind: "warn" });
              try {
                const result = await api.post("/api/memories", {
                  scope,
                  request_id: requestId,
                  session_id: sessionId,
                  content,
                  author,
                });
                close();
                const admission = result.admission || {};
                toast(
                  result.stored
                    ? `已写入（revision ${result.revision}）`
                    : `写入门控未收录：${admission.reason || "unknown"}${admission.duplicate_of ? `，重复于 ${admission.duplicate_of}` : ""}`,
                  { kind: result.stored ? "ok" : "warn" },
                );
                if (scope && scope !== state.filters.scope) {
                  state.filters.scope = scope;
                  drawFilters();
                }
                fetchPage();
              } catch (error) {
                toast(describeError(error), { kind: "bad" });
              }
            },
          },
          "写入",
        ),
      ],
    });
  };

  const drawFilters = () => {
    const inputs = {};
    const field = ([key, labelText]) =>
      h(
        "div",
        { class: "field" },
        h("label", { class: "field-label", for: `f-${key}` }, labelText),
        (inputs[key] = h("input", { class: "input", id: `f-${key}`, value: state.filters[key] || "", placeholder: labelText })),
      );
    const select = ([key, labelText, options]) =>
      h(
        "div",
        { class: "field" },
        h("label", { class: "field-label", for: `f-${key}` }, labelText),
        (inputs[key] = h(
          "select",
          { class: "select", id: `f-${key}` },
          options.map((option) => h("option", { value: option.id, selected: (state.filters[key] || "") === option.id }, option.label)),
        )),
      );
    const apply = () => {
      for (const [key, node] of Object.entries(inputs)) {
        const value = node.value.trim();
        if (value) state.filters[key] = value;
        else delete state.filters[key];
      }
      state.page = 1;
      fetchPage();
    };
    const reset = () => {
      state.filters = { sort: "newest" };
      state.page = 1;
      drawFilters();
      fetchPage();
    };
    replace(
      filterPanel,
      panel({
        span: 12,
        title: "筛选",
        subtitle: "组合条件；类型与槽位需要扫描全库，条件越宽越慢",
        body: [
          h("div", { class: "form-grid" }, TEXT_FIELDS.map(field), SELECT_FIELDS.map(select)),
          h(
            "div",
            { class: "row" },
            h("button", { class: "btn btn-primary", onclick: apply }, icon("search", { size: 15 }), "查询"),
            h("button", { class: "btn btn-ghost", onclick: reset }, "重置"),
            h("span", { class: "push" }),
            h("button", { class: "btn btn-sm", onclick: () => exportAll("json") }, icon("download", { size: 14 }), "导出 JSON"),
            h("button", { class: "btn btn-sm", onclick: () => exportAll("csv") }, icon("download", { size: 14 }), "导出 CSV"),
            canWrite() ? h("button", { class: "btn btn-sm", onclick: createDialog }, icon("plus", { size: 14 }), "新建切片") : null,
            canWrite() ? h("button", { class: "btn btn-sm", onclick: importDialog }, icon("upload", { size: 14 }), "导入") : null,
          ),
        ],
      }),
    );
  };

  replace(
    head,
    h("div", {}, h("h1", {}, "记忆浏览"), h("p", { class: "lede" }, "按 scope、请求、角色、经验槽位、符号与向量筛选；点击任意行查看 provenance 与血缘。")),
    h("div", { class: "actions" }, h("button", { class: "btn", onclick: () => fetchPage() }, icon("refresh", { size: 15 }), "刷新")),
  );

  drawFilters();
  await fetchPage();
  if (ctx.params?.chunkId) openDetail(ctx.params.chunkId);
  return root;
}

function detailBody(detail) {
  const card = [
    ["症状", detail.symptom],
    ["根因", detail.root_cause],
    ["动作", detail.action],
    ["失败尝试", detail.failed_attempts],
    ["验证", detail.validation],
    ["前置条件", detail.preconditions],
  ].filter(([, value]) => value);
  return h(
    "div",
    { class: "stack" },
    kv([
      ["切片 ID", h("span", { class: "mono" }, detail.id)],
      ["scope", detail.scope],
      ["请求 / 会话", `${detail.request_id} / ${detail.session_id}`],
      ["消息", `${detail.message_id} #${detail.message_index}`],
      ["角色 / 结果", `${detail.role} / ${detail.outcome}`],
      ["时间", `${datetime(detail.timestamp)}（${relative(detail.timestamp)}）`],
      ["revision", detail.revision ?? "—"],
      ["区间", `${detail.start}–${detail.end}`],
      ["向量", detail.has_vector ? `${detail.vector_fingerprint} · ${detail.vector_dimension}d` : "无"],
      ["路径", (detail.paths || []).join(" ") || "—"],
      ["符号", (detail.symbols || []).join(" ") || "—"],
    ]),
    card.length ? h("div", { class: "stack" }, h("div", { class: "chart-title" }, "经验卡"), kv(card)) : null,
    h("div", { class: "stack" }, h("div", { class: "chart-title" }, "切片正文"), h("pre", { class: "code" }, detail.text)),
    h("div", { class: "stack" }, h("div", { class: "chart-title" }, "来源消息"), h("pre", { class: "code" }, detail.source_content || "—")),
    detail.evidence_fields?.length ? h("div", { class: "stack" }, h("div", { class: "chart-title" }, "证据字段"), jsonView(detail.evidence_fields)) : null,
    detail.lineage?.length ? h("div", { class: "stack" }, h("div", { class: "chart-title" }, "血缘"), jsonView(detail.lineage)) : null,
    detail.stats?.length ? h("div", { class: "stack" }, h("div", { class: "chart-title" }, "使用统计"), jsonView(detail.stats)) : null,
    detail.neighbors?.length
      ? h(
          "div",
          { class: "stack" },
          h("div", { class: "chart-title" }, "同消息邻居"),
          h("div", { class: "tag-list" }, detail.neighbors.map((item) => h("span", { class: "chip", title: item.preview }, `${item.ordinal}:${item.start}-${item.end}`))),
        )
      : null,
  );
}
