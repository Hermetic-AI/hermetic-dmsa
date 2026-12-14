// 榜单视图的列定义与导出构造：排名表、未排名表与 CSV / Markdown 导出。

import { h } from "../dom.js";
import { num, bytes, datetime, relative, metricLabel, shortId } from "../format.js";
import { headlineChips, kindBadge, metricText } from "./eval-shared.js";
import { markdownDocument, toCsv } from "./eval-export.js";

export const REASONS = { metric_not_available: "缺少所选指标" };
export const reasonLabel = (reason) => REASONS[reason] || reason || "—";
export const directionText = (higher) => (higher ? "越高越好" : "越低越好");

const datasetOf = (row) => row.run_metadata?.dataset || row.run_metadata?.manifest || "";
const commitOf = (row) => row.run_metadata?.git_commit || "";

/** 可用指标芯片组；空列表说明该运行没有任何关键指标。 */
export const metricChips = (keys) =>
  keys.length
    ? h("div", { class: "tag-list" }, keys.map((key) => h("span", { class: "chip", title: key }, metricLabel(key))))
    : h("span", { class: "dim" }, "无关键指标");

/** 已排名表格的列。 */
export function rankedColumns(metric) {
  return [
    { key: "rank", label: "#", align: "right", render: (row) => h("span", { class: "num" }, row.rank) },
    { key: "run_id", label: "run_id", render: (row) => h("span", { class: "cell-id", title: row.file || "" }, row.run_id) },
    { key: "kind", label: "类型", render: (row) => kindBadge(row.kind) },
    {
      key: "evaluation_type",
      label: "评测类型",
      render: (row) =>
        h(
          "span",
          { class: "truncate", style: "max-width:200px;display:inline-block", title: row.evaluation_type_source || "" },
          row.evaluation_type || "unknown",
        ),
    },
    {
      key: "value",
      label: metricLabel(metric),
      align: "right",
      render: (row) => h("span", { class: "num" }, metricText(metric, row.value)),
    },
    {
      key: "dataset",
      label: "数据集",
      render: (row) =>
        h(
          "span",
          { class: "truncate", style: "max-width:240px;display:inline-block", title: datasetOf(row) },
          datasetOf(row) || "—",
        ),
    },
    {
      key: "git_commit",
      label: "git commit",
      render: (row) => h("span", { class: "mono", title: commitOf(row) }, shortId(commitOf(row), 10) || "—"),
    },
    { key: "row_count", label: "行数", align: "right", render: (row) => num(row.row_count) },
    { key: "size_bytes", label: "体积", align: "right", render: (row) => bytes(row.size_bytes) },
    {
      key: "modified_at",
      label: "时间",
      render: (row) => h("span", { title: datetime(row.modified_at) }, relative(row.modified_at)),
    },
    { key: "headline", label: "其他关键指标", render: (row) => headlineChips(row.headline, 3) },
  ];
}

/** 未排名表格的列：必须展示该运行实际可用的指标。 */
export function unrankedColumns() {
  return [
    { key: "run_id", label: "run_id", render: (row) => h("span", { class: "cell-id", title: row.file || "" }, row.run_id) },
    { key: "kind", label: "类型", render: (row) => kindBadge(row.kind) },
    { key: "evaluation_type", label: "评测类型", render: (row) => row.evaluation_type || "unknown" },
    { key: "reason", label: "原因", render: (row) => reasonLabel(row.reason) },
    { key: "available_metrics", label: "可用指标", render: (row) => metricChips(row.available_metrics || []) },
  ];
}

const RANKED_EXPORT = [
  { key: "rank", label: "排名" },
  { key: "run_id", label: "run_id" },
  { key: "file", label: "文件" },
  { key: "kind", label: "类型" },
  { key: "evaluation_type", label: "评测类型" },
  { key: "value", label: "值" },
  { key: "row_count", label: "行数" },
  { key: "size_bytes", label: "体积" },
  { key: "modified_at", label: "修改时间", get: (row) => datetime(row.modified_at) },
];

const UNRANKED_EXPORT = [
  { key: "run_id", label: "run_id" },
  { key: "file", label: "文件" },
  { key: "kind", label: "类型" },
  { key: "evaluation_type", label: "评测类型" },
  { key: "reason", label: "原因", get: (row) => reasonLabel(row.reason) },
  { key: "available_metrics", label: "可用指标", get: (row) => (row.available_metrics || []).join("|") },
];

/** 合并导出列：状态列区分已排名与未排名，任何运行都不会被丢掉。 */
function mergedColumns(metric) {
  return [
    { key: "status", label: "状态" },
    { key: "rank", label: "排名" },
    { key: "run_id", label: "run_id" },
    { key: "file", label: "文件" },
    { key: "kind", label: "类型" },
    { key: "evaluation_type", label: "评测类型" },
    { key: "evaluation_type_source", label: "评测类型来源" },
    { key: "value", label: metric ? metricLabel(metric) : "值" },
    { key: "reason", label: "未排名原因", get: (row) => (row.reason ? reasonLabel(row.reason) : "") },
    { key: "available_metrics", label: "可用指标", get: (row) => (row.available_metrics || []).join("|") },
    { key: "row_count", label: "行数" },
    { key: "size_bytes", label: "体积" },
    { key: "modified_at", label: "修改时间", get: (row) => datetime(row.modified_at) },
  ];
}

/**
 * 构造榜单导出内容（只用已加载的榜单载荷）。
 * @param {any} board 榜单载荷
 * @param {string} evaluationType 当前评测类型筛选
 * @returns {{count: number, csv: () => string, markdown: () => string}}
 */
export function boardExport(board, evaluationType) {
  const rows = board?.rows || [];
  const unranked = board?.unranked || [];
  const metric = board?.metric || "";
  const records = [
    ...rows.map((row) => ({ ...row, status: "ranked" })),
    ...unranked.map((row) => ({ ...row, status: "unranked" })),
  ];
  return {
    count: records.length,
    csv: () => toCsv(mergedColumns(metric), records),
    markdown: () =>
      markdownDocument({
        title: `指标榜单 · ${metricLabel(metric)}`,
        meta: [
          ["指标", metric],
          ["方向", directionText(Boolean(board?.higher_is_better))],
          ["评测类型筛选", evaluationType || "全部"],
          ["已排名 / 总数", `${num(board?.ranked ?? rows.length)} / ${num(board?.total ?? records.length)}`],
        ],
        sections: [
          { heading: "已排名", columns: RANKED_EXPORT, records: rows },
          { heading: "未参与该指标排序", columns: UNRANKED_EXPORT, records: unranked },
        ],
      }),
  };
}
