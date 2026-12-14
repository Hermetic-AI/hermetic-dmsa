// 数据集注册表视图：条目汇总、筛选、文件浏览与预览。

import { h, replace } from "../dom.js";
import { api, abortScope } from "../api.js";
import { num, bytes } from "../format.js";
import { panel, stat } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { openDrawer } from "../components/drawer.js";
import { jsonView } from "../components/json.js";
import { barChart } from "../charts/bar.js";
import { icon } from "../icons.js";
import {
  DEPTHS,
  AVAILABILITY,
  PREVIEW_LIMIT,
  keyPath,
  errorBox,
  field,
  matches,
  breadcrumb,
  registryColumns,
  filesTable,
  previewBody,
  openEntry,
} from "./datasets-shared.js";

export const meta = {
  title: "数据集注册表",
  group: "数据集",
  description: "本地基准数据集、文件浏览与预览",
};

export async function render(ctx) {
  const scope = abortScope();
  const state = {
    items: [],
    sources: {},
    selected: null,
    filters: { q: ctx.query.q || "", source: ctx.query.source || "", available: ctx.query.available || "" },
    browser: {
      path: ctx.query.path || "",
      depth: Number(ctx.query.depth || 1),
      limit: Number(ctx.query.limit || 200),
    },
    file: ctx.query.file || "",
  };

  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const bento = h("div", { class: "bento" });
  const registryBox = h("div", { class: "stack" });
  const browserBox = h("div", { class: "stack" });
  const previewBox = h("div", { class: "stack" });
  root.append(head, bento);
  replace(bento, skeleton({ rows: 6, height: 96 }));
  replace(
    head,
    h(
      "div",
      {},
      h("h1", {}, "数据集注册表"),
      h(
        "p",
        { class: "lede" },
        "合并 datasets/_manifest.json 与 data/vertical-eval/MANIFEST.json；路径一律是相对仓库根的标签，文件浏览与预览不会越出数据集根目录。",
      ),
    ),
    h(
      "div",
      { class: "actions" },
      h("button", { class: "btn", onclick: () => ctx.refresh() }, icon("refresh", { size: 15 }), "刷新"),
      h("a", { class: "btn btn-primary", href: "#/datasets/builder" }, icon("builder", { size: 15 }), "清单构建器"),
    ),
  );

  let registry;
  try {
    registry = await api.get("/api/datasets", { signal: scope.signal });
  } catch (error) {
    replace(bento, errorBox(error));
    return root;
  }
  state.items = registry.items || [];
  state.sources = registry.sources || {};

  const loadPreview = async (path) => {
    const item = state.selected;
    if (!item) return;
    state.file = path;
    replace(previewBox, skeleton({ rows: 5, height: 22 }));
    try {
      const data = await api.get(`/api/datasets/${keyPath(item.key)}/preview`, {
        query: { path, limit: PREVIEW_LIMIT },
        signal: scope.signal,
      });
      replace(
        previewBox,
        previewBody(data, (record) =>
          openDrawer({
            title: "记录详情",
            subtitle: `${data.path} · ${data.kind || "—"}`,
            body: jsonView(record, { maxHeight: 480 }),
            width: 560,
          }),
        ),
      );
    } catch (error) {
      replace(previewBox, errorBox(error));
    }
  };

  const enter = (path) => {
    state.browser.path = path;
    loadFiles();
  };

  const loadFiles = async () => {
    const item = state.selected;
    if (!item) return;
    if (!item.available) {
      replace(browserBox, emptyState({ title: "目录不可用", hint: `${item.path} 在本机不存在，无法浏览文件。` }));
      return;
    }
    replace(browserBox, skeleton({ rows: 5, height: 22 }));
    try {
      const data = await api.get(`/api/datasets/${keyPath(item.key)}/files`, {
        query: { path: state.browser.path, depth: state.browser.depth, limit: state.browser.limit },
        signal: scope.signal,
      });
      drawFiles(data);
    } catch (error) {
      replace(browserBox, errorBox(error));
    }
  };

  const drawFiles = (data) => {
    const pathInput = h("input", { class: "input mono", id: "ds-path", value: state.browser.path, placeholder: "相对数据集根的目录" });
    const depthSelect = h(
      "select",
      { class: "select", id: "ds-depth" },
      DEPTHS.map((option) => h("option", { value: option.id, selected: String(state.browser.depth) === option.id }, option.label)),
    );
    const limitInput = h("input", { class: "input", id: "ds-limit", type: "number", min: "1", max: "500", value: String(state.browser.limit) });
    replace(
      browserBox,
      h(
        "div",
        { class: "toolbar" },
        field("路径", "ds-path", pathInput),
        field("深度", "ds-depth", depthSelect),
        field("条数上限", "ds-limit", limitInput),
        h(
          "button",
          {
            class: "btn btn-primary",
            onclick: () => {
              state.browser = {
                path: pathInput.value.trim(),
                depth: Number(depthSelect.value) || 1,
                limit: Number(limitInput.value) || 200,
              };
              loadFiles();
            },
          },
          icon("search", { size: 15 }),
          "载入",
        ),
      ),
      breadcrumb(data.path, enter),
      filesTable(data, { onEnter: enter, onPreview: loadPreview }),
    );
  };

  const drawRegistry = () => {
    const rows = state.items.filter((item) => matches(item, state.filters));
    const keyword = h("input", { class: "input", id: "ds-q", value: state.filters.q, placeholder: "key / 仓库 / 许可证 / 备注" });
    const sourceOptions = [
      { id: "", label: "全部来源" },
      ...Object.keys(state.sources).map((name) => ({ id: name, label: `${name} · ${num(state.sources[name])}` })),
    ];
    const source = h(
      "select",
      { class: "select", id: "ds-source" },
      sourceOptions.map((option) => h("option", { value: option.id, selected: state.filters.source === option.id }, option.label)),
    );
    const available = h(
      "select",
      { class: "select", id: "ds-available" },
      AVAILABILITY.map((option) => h("option", { value: option.id, selected: state.filters.available === option.id }, option.label)),
    );
    replace(
      registryBox,
      h(
        "div",
        { class: "toolbar" },
        field("关键词", "ds-q", keyword),
        field("来源", "ds-source", source),
        field("可用性", "ds-available", available),
        h(
          "button",
          {
            class: "btn btn-primary",
            onclick: () => {
              state.filters = { q: keyword.value.trim(), source: source.value, available: available.value };
              drawRegistry();
            },
          },
          icon("filter", { size: 15 }),
          "筛选",
        ),
        h(
          "button",
          {
            class: "btn btn-ghost",
            onclick: () => {
              state.filters = { q: "", source: "", available: "" };
              drawRegistry();
            },
          },
          "重置",
        ),
      ),
      dataTable({
        dense: true,
        maxHeight: 420,
        rowKey: (row) => row.key,
        selectedKey: state.selected?.key,
        onRowClick: (row) => {
          select(row.key);
          openEntry(row);
        },
        columns: registryColumns(),
        rows,
        empty: emptyState({ title: "注册表为空", hint: "两个来源的清单都不存在或没有条目。" }),
      }),
      h("div", { class: "muted" }, `显示 ${num(rows.length)} / ${num(state.items.length)} 条`),
    );
  };

  const select = (key, reset = true) => {
    const item = state.items.find((row) => row.key === key);
    if (!item) return;
    state.selected = item;
    if (reset) {
      state.browser.path = "";
      state.file = "";
    }
    drawRegistry();
    loadFiles();
    if (state.file) loadPreview(state.file);
    else replace(previewBox, emptyState({ title: "未选择文件", hint: "在文件浏览中点击任意文件即可预览。" }));
  };

  const totalBytes = state.items.reduce((sum, item) => sum + Number(item.bytes || 0), 0);
  const top = [...state.items]
    .sort((left, right) => Number(right.bytes || 0) - Number(left.bytes || 0))
    .slice(0, 8)
    .map((item) => ({ label: item.key, value: Number(item.bytes || 0) }));
  const kpi = (label, value, hint) => panel({ span: 3, className: "is-interactive", body: stat({ label, value, hint }) });

  replace(bento);
  bento.append(
    kpi("注册条目", num(registry.total), `${num(state.items.length)} 条来自两个清单`),
    kpi("本地可用", num(registry.available), "目录真实存在"),
    kpi("总体积", bytes(totalBytes), "清单登记的字节数"),
    kpi("来源", num(Object.keys(state.sources).length), Object.values(registry.manifests || {}).join(" · ") || "—"),
    panel({
      span: 12,
      title: "体积分布",
      subtitle: "按登记字节数排序的前 8 个数据集",
      body: top.length
        ? barChart({ data: top, height: 180, horizontal: true, format: (value) => bytes(value), maxBars: 8 })
        : emptyState({ title: "暂无数据", hint: "注册表为空。" }),
    }),
    panel({ span: 12, title: "注册表", subtitle: "点击任意行查看条目元数据并载入文件浏览", body: registryBox }),
    panel({ span: 6, title: "文件浏览", subtitle: "点击目录进入，点击文件预览", body: browserBox }),
    panel({ span: 6, title: "预览", subtitle: "超过 32 MB 或二进制文件只回元数据与本地读取提示", body: previewBox }),
  );

  drawRegistry();
  const initial = state.items.find((item) => item.key === ctx.query.key);
  if (initial) select(initial.key, false);
  else {
    replace(browserBox, emptyState({ title: "未选择数据集", hint: "点击注册表中的任意一行开始浏览。" }));
    replace(previewBox, emptyState({ title: "未选择文件", hint: "先选择一个数据集，再点击文件。" }));
  }
  return root;
}
