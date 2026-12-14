// 评测详情：逐任务行的服务端分页、筛选、行抽屉、当前页导出与「送入标注」。

import { h, replace } from "../dom.js";
import { api } from "../api.js";
import { num, metricLabel } from "../format.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { openDrawer } from "../components/drawer.js";
import { canWrite } from "../store.js";
import { errorAlert } from "./eval-shared.js";
import { exportActions } from "./eval-export.js";
import { cell, columnKeys, rowDrawerBody } from "./eval-detail-rows-cells.js";
import { rowsExport } from "./eval-detail-rows-export.js";
import { createLabelingSender, rowCaseId, scopeSelect, sendButton } from "./eval-detail-rows-labeling.js";
import { loadScopeOptions } from "./training-shared.js";

const DEFAULT_PAGE_SIZE = 40;

/**
 * 构造逐任务行面板。
 * @param {{runId: string, signal: AbortSignal, navigate?: (path: string) => void, armOptions?: string[],
 *          noiseOptions?: string[], kindOptions?: string[], questionTypes?: string[]}} options
 * @returns {HTMLElement}
 */
export function rowsPanel({ runId, signal, navigate, armOptions = [], noiseOptions = [], kindOptions = [], questionTypes = [] }) {
  const state = {
    filters: {},
    page: 1,
    pageSize: DEFAULT_PAGE_SIZE,
    items: [],
    total: 0,
    pages: 1,
    scope: "",
    scopeOptions: [],
  };
  const filters = h("div", { class: "toolbar" });
  const tools = h("div", { class: "row" });
  const scopeAlert = h("div", {});
  const sendAlert = h("div", {});
  const body = h("div", { class: "stack" });
  const pager = h("div", { class: "row" });
  const base = `/api/eval/runs/${encodeURIComponent(runId)}/rows`;
  // dataTable 的 render 只拿到行对象：用 WeakMap 还原行在当前页里的位置。
  let positions = new WeakMap();

  const filtered = () => Object.keys(state.filters).length > 0;
  // 后端在每一行上带 row_index（未筛选行序），因此带筛选时也能安全定位；
  // 旧响应没有该字段时退回"未筛选时按页内位置推算"。
  const rowIndexOf = (index) => {
    const item = state.items[index];
    if (item && Number.isInteger(item.row_index)) return item.row_index;
    return filtered() ? null : (state.page - 1) * state.pageSize + index;
  };
  const filterText = () => {
    const parts = Object.entries(state.filters).filter(([, value]) => value);
    return parts.length ? parts.map(([key, value]) => `${key}=${value}`).join(" · ") : "无";
  };

  const sender = createLabelingSender({
    runId,
    signal,
    navigate,
    getScope: () => state.scope,
    onError: (error) => replace(sendAlert, errorAlert(error)),
  });

  const send = (row, rowIndex, button) => {
    replace(sendAlert);
    return sender(row, rowIndex, button);
  };

  const setFilter = (key, value) => {
    if (value) state.filters[key] = value;
    else delete state.filters[key];
    state.page = 1;
    fetchPage();
  };

  const field = (key, labelText, choices) => {
    const id = `row-${key}`;
    const label = h("label", { class: "field-label", for: id }, labelText);
    if (!choices.length) {
      return h(
        "div",
        { class: "field" },
        label,
        h("input", {
          class: "input",
          id,
          value: state.filters[key] || "",
          placeholder: "留空为全部",
          onchange: (event) => setFilter(key, event.target.value.trim()),
        }),
      );
    }
    return h(
      "div",
      { class: "field" },
      label,
      h(
        "select",
        { class: "select", id, onchange: (event) => setFilter(key, event.target.value) },
        h("option", { value: "" }, "全部"),
        choices.map((choice) => h("option", { value: choice, selected: state.filters[key] === choice }, choice)),
      ),
    );
  };

  const drawFilters = () => {
    replace(
      filters,
      field("arm", "arm", armOptions),
      field("kind", "任务类型", kindOptions),
      field("noise", "噪声档", noiseOptions),
      field("question_type", "问题类型", questionTypes),
      h(
        "button",
        {
          class: "btn btn-ghost",
          onclick: () => {
            state.filters = {};
            state.page = 1;
            drawFilters();
            fetchPage();
          },
        },
        "重置",
      ),
    );
  };

  const openRow = (row) => {
    openDrawer({
      title: "逐任务行",
      subtitle: String(row.task_id || row.question_id || ""),
      body: rowDrawerBody(row),
      footer: (close) => [h("button", { class: "btn btn-primary", onclick: close }, "关闭")],
    });
  };

  const drawTools = () => {
    const exported = rowsExport({
      runId,
      items: state.items,
      page: state.page,
      pages: state.pages,
      total: state.total,
      filterText,
      rowIndexOf,
    });
    replace(
      tools,
      exportActions({
        base: `dmsa-eval-run-${runId}-rows`,
        suffix: `page-${state.page}`,
        count: exported.count,
        hint: exported.hint,
        csv: exported.csv,
        markdown: exported.markdown,
      }),
      canWrite()
        ? scopeSelect(state.scopeOptions, state.scope, (value) => {
            state.scope = value;
          })
        : null,
      canWrite() ? h("span", { class: "muted" }, "送入标注会真实回放一次检索；标签仍需人工逐条确认。") : null,
    );
  };

  const drawTable = () => {
    replace(
      body,
      dataTable({
        dense: true,
        maxHeight: 520,
        onRowClick: (row) => openRow(row),
        columns: [
          ...columnKeys(state.items).map((key) => ({ key, label: metricLabel(key), render: (row) => cell(row[key]) })),
          {
            key: "actions",
            label: "",
            className: "col-actions",
            render: (row) => {
              const index = positions.get(row);
              const rowIndex = index === undefined ? null : rowIndexOf(index);
              const addressable = rowIndex !== null || rowCaseId(row) !== "";
              return h(
                "div",
                { class: "row-tight" },
                h(
                  "button",
                  {
                    class: "btn btn-sm btn-ghost",
                    onclick: (event) => {
                      event.stopPropagation();
                      openRow(row);
                    },
                  },
                  "详情",
                ),
                canWrite()
                  ? sendButton({
                      addressable,
                      onSend: (button) => send(row, rowIndex, button),
                    })
                  : null,
              );
            },
          },
        ],
        rows: state.items,
        empty: emptyState({ title: "没有匹配的任务行", hint: "放宽筛选条件后重试。" }),
      }),
    );
  };

  const drawPager = () => {
    replace(
      pager,
      h("span", { class: "muted" }, `共 ${num(state.total)} 行 · 第 ${state.page} / ${state.pages} 页`),
      h("span", { class: "push" }),
      h(
        "button",
        {
          class: "btn btn-sm",
          disabled: state.page <= 1,
          onclick: () => {
            state.page -= 1;
            fetchPage();
          },
        },
        "上一页",
      ),
      h(
        "button",
        {
          class: "btn btn-sm",
          disabled: state.page >= state.pages,
          onclick: () => {
            state.page += 1;
            fetchPage();
          },
        },
        "下一页",
      ),
    );
  };

  const fetchPage = async () => {
    replace(body, skeleton({ rows: 6, height: 22 }));
    try {
      const data = await api.get(base, { query: { ...state.filters, page: state.page }, signal });
      state.items = data.items || [];
      state.total = data.total || 0;
      state.pages = data.pages || 1;
      state.pageSize = Number(data.page_size) || state.items.length || DEFAULT_PAGE_SIZE;
      positions = new WeakMap();
      state.items.forEach((item, index) => {
        if (item && typeof item === "object") positions.set(item, index);
      });
      drawTable();
      drawPager();
      drawTools();
    } catch (error) {
      replace(body, errorAlert(error));
      drawTools();
    }
  };

  const loadScopes = async () => {
    if (!canWrite()) return;
    try {
      state.scopeOptions = await loadScopeOptions(signal);
      state.scope = state.scopeOptions[0]?.id || "";
    } catch (error) {
      replace(scopeAlert, errorAlert(error));
    }
    drawTools();
  };

  drawFilters();
  drawTools();
  loadScopes();
  fetchPage();
  return panel({
    span: 12,
    title: "逐任务行",
    subtitle: "服务端分页：产物再大也只读取当前页",
    flush: true,
    body: [filters, tools, scopeAlert, sendAlert, body],
    foot: pager,
  });
}
