// 运行详情的导出构造：扁平指标明细与 arm × 噪声矩阵（只用已加载的详情载荷）。

import { num, bytes, datetime, metricLabel } from "../format.js";
import { higherIsBetter } from "./eval-shared.js";
import { markdownDocument, toCsv } from "./eval-export.js";

/**
 * 构造运行详情导出内容。
 * @param {{runId: string, detail: any, summary: any, metadata: any, headline: any, matrix: any, metric: string}} options
 * @returns {{count: number, csv: () => string, markdown: () => string}}
 */
export function detailExport({ runId, detail, summary, metadata, headline, matrix, metric }) {
  const merged = { ...(summary?.metrics || {}), ...(headline || {}) };
  const records = Object.keys(merged)
    .sort()
    .map((key) => ({ key, value: merged[key] }));
  const columns = [
    { key: "key", label: "指标" },
    { key: "label", label: "名称", get: (row) => metricLabel(row.key) },
    { key: "value", label: "值" },
    { key: "direction", label: "方向", get: (row) => (higherIsBetter(row.key) ? "越高越好" : "越低越好") },
  ];
  const arms = Object.keys(matrix || {});
  const levels = Array.from(new Set(arms.flatMap((arm) => Object.keys(matrix[arm] || {}))));
  const matrixSection =
    metric && arms.length && levels.length
      ? {
          heading: `arm × 噪声矩阵 · ${metricLabel(metric)}`,
          columns: [
            { key: "arm", label: "arm" },
            ...levels.map((level) => ({ key: level, label: level, get: (row) => row.values[level] ?? "" })),
          ],
          records: arms.map((arm) => ({
            arm,
            values: Object.fromEntries(levels.map((level) => [level, matrix[arm]?.[level]?.[metric]])),
          })),
        }
      : null;
  return {
    count: records.length,
    csv: () => toCsv(columns, records),
    markdown: () =>
      markdownDocument({
        title: `运行 ${runId}`,
        meta: [
          ["文件", summary?.file || "—"],
          ["类型", summary?.kind || "—"],
          ["评测类型", detail?.evaluation_type || "unknown"],
          ["数据集 / 清单", metadata?.dataset || metadata?.manifest || "—"],
          ["git commit", metadata?.git_commit || "—"],
          ["任务行数", num(summary?.row_count)],
          ["体积", bytes(summary?.size_bytes)],
          ["修改时间", datetime(summary?.modified_at)],
        ],
        sections: [{ heading: "指标明细", columns, records }, matrixSection],
      }),
  };
}
