// 评测导出：CSV / Markdown 生成、浏览器下载与导出按钮组。
// 契约：
// - 只导出视图已经加载的数据，绝不新增后端接口；
// - 列定义统一为 [{key, label, get?(row, index)}]，get 缺省时取 row[key]；
// - Markdown 一律包含 OFFICIAL_LINE（官方成绩：null · 本地代理指标）；
// - 分页数据只导出当前页，由调用方在文件名与文案里说明。

import { h } from "../dom.js";
import { describeError } from "../api.js";
import { num } from "../format.js";
import { toast } from "../components/toast.js";
import { icon } from "../icons.js";

/** 口径声明行：任何 Markdown 导出都必须原样包含。 */
export const OFFICIAL_LINE = "官方成绩：null · 本地代理指标";

const MIME = { csv: "text/csv", md: "text/markdown" };
const UNSAFE = /[\\/:*?"<>|\s]+/g;

/** 把 base + suffix 拼成安全的文件名（不含扩展名）。 */
export function fileName(base, suffix) {
  const parts = [base, suffix].filter((part) => part !== undefined && part !== null && part !== "");
  const text = parts
    .map((part) => String(part).replace(UNSAFE, "-").replace(/^-+|-+$/g, ""))
    .filter(Boolean)
    .join("-");
  return (text || "dmsa-export").slice(0, 120);
}

/** 触发浏览器下载；沿用 memories.js / dataset-builder-shared.js 的既有写法。 */
export function download(filename, text, mime = "text/plain") {
  const blob = new Blob([text], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const link = h("a", { href: url, download: filename });
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

const readCell = (column, row, index) =>
  typeof column.get === "function" ? column.get(row, index) : row?.[column.key];

const plain = (value) => {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
};

/** CSV 单元格：全部加引号并转义内部引号。 */
const csvField = (value) => `"${plain(value).replace(/"/g, '""')}"`;

/** Markdown 单元格：转义竖线并把换行压成空格。 */
const mdField = (value) => plain(value).replace(/\|/g, "\\|").replace(/\r?\n/g, " ");

/** 生成 CSV 文本：首行是列标签。 */
export function toCsv(columns, records) {
  const cols = (columns || []).filter(Boolean);
  const rows = Array.isArray(records) ? records : [];
  const head = cols.map((column) => csvField(column.label ?? column.key)).join(",");
  return [head, ...rows.map((row, index) => cols.map((column) => csvField(readCell(column, row, index))).join(","))].join("\n");
}

/** 生成 Markdown 表格文本。 */
export function toMarkdownTable(columns, records) {
  const cols = (columns || []).filter(Boolean);
  const rows = Array.isArray(records) ? records : [];
  const head = `| ${cols.map((column) => mdField(column.label ?? column.key)).join(" | ")} |`;
  const rule = `| ${cols.map(() => "---").join(" | ")} |`;
  return [head, rule, ...rows.map((row, index) => `| ${cols.map((column) => mdField(readCell(column, row, index))).join(" | ")} |`)].join("\n");
}

/**
 * 生成 Markdown 文档：标题 + 口径声明 + 元信息 + 若干小节。
 * @param {{title: string, meta?: Array<[any, any]>, sections?: Array<{heading?: string, text?: string, columns?: any[], records?: any[]}>}} options
 */
export function markdownDocument({ title, meta = [], sections = [] }) {
  const parts = [`# ${title}`, "", OFFICIAL_LINE, ""];
  const facts = (meta || []).filter(Boolean);
  if (facts.length) {
    parts.push(...facts.map(([key, value]) => `- ${key}：${mdField(value)}`), "");
  }
  for (const section of sections || []) {
    if (!section) continue;
    if (section.heading) parts.push(`## ${section.heading}`, "");
    if (section.text) parts.push(section.text, "");
    if (section.columns) parts.push(toMarkdownTable(section.columns, section.records || []), "");
  }
  return `${parts.join("\n").trimEnd()}\n`;
}

/**
 * 导出按钮组：CSV + Markdown。
 * @param {{base: string, suffix?: any, count?: number | (() => number), csv: () => string, markdown: () => string, hint?: any}} options
 * @returns {HTMLElement}
 */
export function exportActions({ base, suffix = "", count = 0, csv, markdown, hint }) {
  const name = fileName(base, suffix);
  const size = () => (typeof count === "function" ? Number(count()) || 0 : Number(count) || 0);
  const run = (ext, build) => () => {
    const total = size();
    if (!total) {
      toast("没有可导出的数据", { kind: "warn" });
      return;
    }
    try {
      download(`${name}.${ext}`, build(), MIME[ext]);
      toast(`已导出 ${num(total)} 条记录 · ${name}.${ext}`, { kind: "ok" });
    } catch (error) {
      toast(describeError(error), { kind: "bad" });
    }
  };
  const button = (label, ext, build) =>
    h(
      "button",
      { class: "btn btn-sm", type: "button", onclick: run(ext, build) },
      icon("download", { size: 14 }),
      label,
    );
  return h(
    "div",
    { class: "row-tight" },
    button("导出 CSV", "csv", csv),
    button("导出 Markdown", "md", markdown),
    hint ? h("span", { class: "muted" }, hint) : null,
  );
}
