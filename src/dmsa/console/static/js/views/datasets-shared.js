// 数据集视图共用构件：徽章、筛选、面包屑、注册表列、文件表格、预览与条目抽屉。

import { h } from "../dom.js";
import { describeError } from "../api.js";
import { num, bytes, relative, datetime, truncate } from "../format.js";
import { kv } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { openDrawer } from "../components/drawer.js";
import { jsonView } from "../components/json.js";
import { icon } from "../icons.js";

export const DEPTHS = [1, 2, 3, 4].map((value) => ({ id: String(value), label: `深度 ${value}` }));
export const AVAILABILITY = [
  { id: "", label: "全部" },
  { id: "yes", label: "本地可用" },
  { id: "no", label: "目录缺失" },
];
export const PREVIEW_LIMIT = 20;

const STATUS_KINDS = { ok: "ok", error: "bad", escapes_root: "bad" };
const MAX_COLUMNS = 8;

/** 把数据集 key 编进 URL 路径：保留斜杠作为路径分隔符，其余字符转义。 */
export const keyPath = (key) => String(key).split("/").map(encodeURIComponent).join("/");

/** 统一的失败提示。 */
export const errorBox = (error) => h("div", { class: "alert alert-bad" }, h("div", {}, describeError(error)));

/** 表单字段：标签 + 控件。 */
export const field = (labelText, id, control) =>
  h("div", { class: "field" }, h("label", { class: "field-label", for: id }, labelText), control);

export const statusBadge = (status) => badge(status || "unknown", { kind: STATUS_KINDS[status] || "neutral" });
export const licenseBadge = (license) =>
  badge(license || "unknown", { kind: license && license !== "unknown" ? "info" : "neutral", dot: false });
export const availabilityBadge = (item) => badge(item.available ? "可用" : "缺失", { kind: item.available ? "ok" : "warn" });

function cellText(value) {
  if (value === null || value === undefined || value === "") return "—";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function cell(value) {
  const text = cellText(value);
  return h("span", { class: "truncate", style: "max-width:220px;display:inline-block", title: text }, truncate(text, 90));
}

/** 关键词 + 来源 + 可用性组合筛选。 */
export function matches(item, filters) {
  const keyword = String(filters.q || "").trim().toLowerCase();
  if (keyword) {
    const haystack = [item.key, item.repo, item.license, item.note, item.path].join(" ").toLowerCase();
    if (!haystack.includes(keyword)) return false;
  }
  if (filters.source && item.source !== filters.source) return false;
  if (filters.available === "yes" && !item.available) return false;
  if (filters.available === "no" && item.available) return false;
  return true;
}

/** 目录面包屑：点击任意一级回到该目录。 */
export function breadcrumb(path, onPick) {
  const segments = path && path !== "." ? String(path).split("/") : [];
  const nodes = [h("button", { class: "btn btn-sm btn-ghost", onclick: () => onPick("") }, "根目录")];
  segments.forEach((segment, index) => {
    const target = segments.slice(0, index + 1).join("/");
    nodes.push(
      icon("chevronRight", { size: 13 }),
      h("button", { class: "btn btn-sm btn-ghost", onclick: () => onPick(target) }, segment),
    );
  });
  return h("div", { class: "row-tight" }, nodes);
}

/** 注册表列定义。 */
export function registryColumns() {
  return [
    { key: "key", label: "key", render: (row) => h("span", { class: "cell-id" }, row.key) },
    { key: "source", label: "来源", render: (row) => h("span", { class: "chip" }, row.source) },
    { key: "kind", label: "类型", render: (row) => row.kind || "—" },
    { key: "license", label: "许可证", render: (row) => licenseBadge(row.license) },
    { key: "bytes", label: "体积", align: "right", render: (row) => bytes(row.bytes) },
    { key: "files", label: "文件数", align: "right", render: (row) => num(row.files) },
    { key: "status", label: "状态", render: (row) => statusBadge(row.status) },
    { key: "available", label: "本地", render: (row) => availabilityBadge(row) },
    {
      key: "path",
      label: "路径",
      render: (row) => h("span", { class: "mono truncate", style: "max-width:260px;display:inline-block", title: row.path }, row.path),
    },
  ];
}

/** 文件列表：截断与跳过告警 + 表格 + 计数。 */
export function filesTable(data, { onEnter, onPreview }) {
  const open = (row) => (row.kind === "dir" ? onEnter(row.path) : onPreview(row.path));
  return h(
    "div",
    { class: "stack" },
    data.truncated ? h("div", { class: "alert alert-warn" }, h("div", {}, `已截断：只列出前 ${num(data.limit)} 条，目录里还有更多条目。`)) : null,
    data.skipped ? h("div", { class: "alert alert-warn" }, h("div", {}, `跳过 ${num(data.skipped)} 个无法访问或越出数据集根目录的条目。`)) : null,
    dataTable({
      dense: true,
      maxHeight: 360,
      rowKey: (row) => row.path,
      onRowClick: open,
      columns: [
        {
          key: "name",
          label: "名称",
          render: (row) =>
            h("span", { class: "row-tight" }, icon(row.kind === "dir" ? "folder" : "file", { size: 14 }), h("span", { class: "mono" }, row.name)),
        },
        {
          key: "kind",
          label: "类型",
          render: (row) => badge(row.kind === "dir" ? "目录" : "文件", { kind: row.kind === "dir" ? "accent" : "neutral", dot: false }),
        },
        { key: "bytes", label: "大小", align: "right", render: (row) => (row.kind === "dir" ? "—" : bytes(row.bytes)) },
        { key: "modified_at", label: "修改", render: (row) => h("span", { title: datetime(row.modified_at) }, relative(row.modified_at)) },
        {
          key: "actions",
          label: "",
          className: "col-actions",
          render: (row) =>
            h(
              "button",
              {
                class: "btn btn-sm btn-ghost",
                onclick: (event) => {
                  event.stopPropagation();
                  open(row);
                },
              },
              row.kind === "dir" ? "进入" : "预览",
            ),
        },
      ],
      rows: data.items || [],
      empty: emptyState({ title: "空目录", hint: "该目录下没有可列出的条目。" }),
    }),
    h("div", { class: "muted" }, `共 ${num(data.total)} 条 · 深度 ${data.depth} · 上限 ${num(data.limit)}`),
  );
}

/** 预览主体：记录表格 / 文本片段 / 拒绝原因与本地读取提示。 */
export function previewBody(data, onRecord) {
  const meta = kv([
    ["路径", h("span", { class: "mono" }, data.path)],
    ["大小", bytes(data.bytes)],
    ["后缀", data.suffix || "—"],
    ["类型", data.kind || "—"],
  ]);
  if (data.preview === false) {
    return h(
      "div",
      { class: "stack" },
      meta,
      h(
        "div",
        { class: "alert alert-warn" },
        h(
          "div",
          {},
          h("div", { class: "alert-title" }, data.reason || "该文件无法在控制台预览"),
          h("div", { class: "mono" }, data.cli_hint || "—"),
        ),
      ),
    );
  }
  if (typeof data.text === "string") {
    return h(
      "div",
      { class: "stack" },
      meta,
      h("pre", { class: "code" }, data.text),
      data.truncated ? h("div", { class: "muted" }, "文本已截断，只显示开头片段。") : null,
    );
  }
  const records = data.records || [];
  const columns = data.columns?.length
    ? data.columns
    : Array.from(
        new Set(records.flatMap((row) => (row && typeof row === "object" && !Array.isArray(row) ? Object.keys(row) : []))),
      ).slice(0, MAX_COLUMNS);
  return h(
    "div",
    { class: "stack" },
    meta,
    h("div", { class: "muted" }, `记录 ${num(data.record_count ?? records.length)} 条${data.truncated ? " · 已截断" : ""}`),
    dataTable({
      dense: true,
      maxHeight: 360,
      rowKey: (row, index) => String(index ?? cellText(row)),
      onRowClick: onRecord,
      columns: columns.map((name, index) => ({
        key: String(name),
        label: String(name),
        render: (row) => cell(Array.isArray(row) ? row[index] : row?.[name]),
      })),
      rows: records,
      empty: emptyState({ title: "没有记录", hint: "文件内容为空。" }),
    }),
  );
}

/** 条目元数据抽屉。 */
export function openEntry(item) {
  openDrawer({
    title: item.key,
    subtitle: `${item.source} · ${item.kind || "—"}`,
    body: h(
      "div",
      { class: "stack" },
      kv([
        ["key", h("span", { class: "mono" }, item.key)],
        ["来源", item.source],
        ["类型", item.kind || "—"],
        ["仓库", item.repo || "—"],
        ["许可证", licenseBadge(item.license)],
        ["状态", statusBadge(item.status)],
        ["本地目录", h("span", { class: "mono" }, item.path)],
        ["体积", bytes(item.bytes)],
        ["文件数", num(item.files)],
        ["备注", item.note || "—"],
      ]),
      item.url ? h("a", { class: "link mono", href: item.url, target: "_blank", rel: "noreferrer" }, item.url) : null,
    ),
    footer: (close) => [
      h("button", { class: "btn btn-ghost", onclick: close }, "关闭"),
      item.url
        ? h("a", { class: "btn", href: item.url, target: "_blank", rel: "noreferrer" }, icon("external", { size: 14 }), "打开来源")
        : null,
    ],
  });
}
