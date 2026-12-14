// 操作审计视图：控制台写操作审计流水的筛选、分页表格与单条记录详情抽屉。

import { h, replace } from "../dom.js";
import { api, abortScope, describeError } from "../api.js";
import { num, datetime, relative, duration, truncate } from "../format.js";
import { panel, kv, sectionTitle } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { openDrawer } from "../components/drawer.js";
import { jsonView } from "../components/json.js";
import { icon } from "../icons.js";

export const meta = { title: "操作审计", group: "记忆", description: "控制台写操作的只追加审计流水：操作者、动作、路径、状态码与耗时" };

const PAGE_SIZES = [40, 100, 200];
const DEFAULT_PAGE_SIZE = 40;
const FILTER_KEYS = ["action", "scope", "status"];
const INTEGER = /^\d+$/;

const statusBadge = (row) => badge(String(row.status ?? "—"), { kind: row.ok ? "ok" : "bad", dot: false });

export async function render(ctx) {
  const scope = abortScope();
  const state = {
    filters: FILTER_KEYS.reduce((acc, key) => {
      const value = String(ctx.query?.[key] ?? "").trim();
      if (value) acc[key] = value;
      return acc;
    }, {}),
    page: Math.max(1, Math.trunc(Number(ctx.query?.page) || 1)),
    pageSize: DEFAULT_PAGE_SIZE,
    items: [],
    total: 0,
    pages: 1,
    available: true,
  };

  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const filterPanel = h("div", {});
  const filterError = h("div", {});
  const tableBody = h("div", { class: "panel-body" });
  const pager = h("div", { class: "row" });
  root.append(
    head,
    filterPanel,
    panel({
      span: 12,
      title: "审计流水",
      subtitle: "最新记录在前；每条变更请求（含被能力开关拒绝与失败的）都会留下一行",
      flush: true,
      body: tableBody,
      foot: pager,
    }),
  );

  const openDetail = (row) => {
    openDrawer({
      title: row.action || "审计记录",
      subtitle: `#${row.id} · ${datetime(row.created_at)}`,
      body: h(
        "div",
        { class: "stack" },
        kv([
          ["记录 ID", h("span", { class: "mono" }, String(row.id))],
          ["时间", `${datetime(row.created_at)}（${relative(row.created_at)}）`],
          ["操作者", row.actor || "—"],
          ["动作", row.action || "—"],
          ["方法 / 路径", `${row.method || "—"} ${row.path || ""}`.trim()],
          ["scope", row.scope || "—"],
          ["状态码", statusBadge(row)],
          ["成功", row.ok ? "是" : "否"],
          ["耗时", duration(row.duration_ms)],
        ]),
        row.detail ? h("div", { class: "stack" }, sectionTitle("失败原因"), h("pre", { class: "code" }, row.detail)) : null,
        sectionTitle("完整记录"),
        jsonView(row, { maxHeight: 360 }),
      ),
      footer: (close) => [h("button", { class: "btn btn-primary", onclick: close }, "关闭")],
    });
  };

  const drawTable = () => {
    if (!state.available) {
      replace(
        tableBody,
        emptyState({
          title: "审计流水不可用",
          hint: "审计库 audit.sqlite 无法打开或读取失败；写操作照常执行，但不会留下记录。",
        }),
      );
      return;
    }
    replace(
      tableBody,
      dataTable({
        dense: true,
        maxHeight: 560,
        rowKey: (row) => row.id,
        onRowClick: (row) => openDetail(row),
        columns: [
          { key: "created_at", label: "时间", render: (row) => h("span", { title: datetime(row.created_at) }, relative(row.created_at)) },
          { key: "actor", label: "操作者", render: (row) => h("span", { class: "cell-id" }, row.actor || "—") },
          { key: "action", label: "动作", render: (row) => h("span", { class: "chip" }, row.action || "—") },
          { key: "method", label: "方法", render: (row) => row.method || "—" },
          {
            key: "path",
            label: "路径",
            render: (row) => h("span", { class: "truncate", style: "max-width:260px;display:inline-block", title: row.path }, truncate(row.path, 80)),
          },
          { key: "scope", label: "scope", render: (row) => h("span", { class: "truncate", style: "max-width:160px;display:inline-block", title: row.scope }, row.scope || "—") },
          { key: "status", label: "状态码", render: (row) => statusBadge(row) },
          { key: "duration_ms", label: "耗时", align: "right", render: (row) => duration(row.duration_ms) },
        ],
        rows: state.items,
        empty: emptyState({ title: "没有匹配的审计记录", hint: "放宽筛选条件，或先在控制台执行一次写操作。" }),
      }),
    );
  };

  const drawPager = () => {
    if (!state.available) {
      replace(pager);
      return;
    }
    replace(
      pager,
      h("span", { class: "muted" }, `共 ${num(state.total)} 条 · 第 ${state.page} / ${state.pages} 页`),
      h("span", { class: "push" }),
      h("label", { class: "field-label", for: "audit-page-size" }, "每页"),
      h(
        "select",
        {
          class: "select",
          id: "audit-page-size",
          onchange: (event) => {
            const size = Math.trunc(Number(event.target.value));
            state.pageSize = PAGE_SIZES.includes(size) ? size : DEFAULT_PAGE_SIZE;
            state.page = 1;
            fetchPage();
          },
        },
        PAGE_SIZES.map((size) => h("option", { value: size, selected: size === state.pageSize }, `${size} 条`)),
      ),
      h("button", { class: "btn btn-sm", disabled: state.page <= 1, onclick: () => { state.page -= 1; fetchPage(); } }, "上一页"),
      h("button", { class: "btn btn-sm", disabled: state.page >= state.pages, onclick: () => { state.page += 1; fetchPage(); } }, "下一页"),
    );
  };

  const fetchPage = async () => {
    replace(tableBody, skeleton({ rows: 6, height: 22 }));
    replace(pager);
    try {
      const data = await api.get("/api/audit", {
        query: { page: state.page, page_size: state.pageSize, ...state.filters },
        signal: scope.signal,
      });
      state.items = Array.isArray(data?.items) ? data.items : [];
      state.total = Number(data?.total) || 0;
      state.pages = Math.max(1, Number(data?.pages) || 1);
      state.page = Math.max(1, Math.trunc(Number(data?.page) || state.page));
      state.available = data?.available !== false;
      drawTable();
      drawPager();
    } catch (error) {
      if (error?.name === "AbortError") return;
      replace(tableBody, h("div", { class: "alert alert-bad" }, h("div", {}, describeError(error))));
    }
  };

  const drawFilters = () => {
    const inputs = {};
    const field = (key, labelText, control) =>
      h("div", { class: "field" }, h("label", { class: "field-label", for: `audit-${key}` }, labelText), (inputs[key] = control));
    const apply = () => {
      const status = inputs.status.value.trim();
      if (status && !INTEGER.test(status)) {
        replace(filterError, h("div", { class: "alert alert-bad" }, h("div", {}, "status 必须是整数状态码，例如 200 或 403。")));
        return;
      }
      replace(filterError);
      for (const key of FILTER_KEYS) {
        const value = inputs[key].value.trim();
        if (value) state.filters[key] = value;
        else delete state.filters[key];
      }
      state.page = 1;
      fetchPage();
    };
    const reset = () => {
      state.filters = {};
      state.page = 1;
      drawFilters();
      fetchPage();
    };
    replace(
      filterPanel,
      panel({
        span: 12,
        title: "筛选",
        subtitle: "action 与 scope 为精确匹配，status 为整数状态码；条件可组合",
        body: [
          h(
            "div",
            { class: "form-grid" },
            field("action", "action", h("input", { class: "input", id: "audit-action", value: state.filters.action || "", placeholder: "如 governance.forget / eval.jobs.cancel / http.post" })),
            field("scope", "scope", h("input", { class: "input", id: "audit-scope", value: state.filters.scope || "", placeholder: "精确匹配 scope" })),
            field("status", "status", h("input", { class: "input", id: "audit-status", type: "number", value: state.filters.status || "", placeholder: "如 200 / 403" })),
          ),
          h(
            "div",
            { class: "row" },
            h("button", { class: "btn btn-primary", type: "button", onclick: apply }, icon("search", { size: 15 }), "查询"),
            h("button", { class: "btn btn-ghost", type: "button", onclick: reset }, "重置"),
          ),
          filterError,
        ],
      }),
    );
  };

  replace(
    head,
    h(
      "div",
      {},
      h("h1", {}, "操作审计"),
      h("p", { class: "lede" }, "控制台每一条变更请求的持久痕迹：操作者由令牌派生，动作由方法与路径推导，被拒绝与失败的请求同样入账。"),
    ),
    h("div", { class: "actions" }, h("button", { class: "btn", type: "button", onclick: () => fetchPage() }, icon("refresh", { size: 15 }), "刷新")),
  );

  drawFilters();
  await fetchPage();

  const dispose = () => {
    window.removeEventListener("console:dispose", dispose);
    scope.abort();
  };
  window.addEventListener("console:dispose", dispose);
  root.destroy = dispose;
  return root;
}
