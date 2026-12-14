// 运行对比的导出构造：参与运行表与指标差分表（只用已加载的对比载荷）。

import { num, datetime } from "../format.js";
import { higherIsBetter } from "./eval-shared.js";
import { markdownDocument, toCsv } from "./eval-export.js";

const baselineOf = (payload) => {
  const runs = payload?.runs || [];
  return runs.find((run) => run.run_id === payload?.baseline) || runs[0] || {};
};

const deltaRecords = (payload) => {
  const deltas = payload?.deltas || {};
  return Object.keys(deltas).map((metric) => ({ metric, deltas: deltas[metric] || {} }));
};

const runColumns = () => [
  { key: "run_id", label: "run_id" },
  { key: "file", label: "文件" },
  { key: "kind", label: "类型" },
  { key: "evaluation_type", label: "评测类型", get: (row) => row.evaluation_type || "unknown" },
  { key: "row_count", label: "行数" },
  { key: "size_bytes", label: "体积" },
  { key: "modified_at", label: "修改时间", get: (row) => datetime(row.modified_at) },
];

const deltaColumns = (payload) => {
  const baseline = baselineOf(payload);
  const columns = [
    { key: "metric", label: "指标" },
    { key: "direction", label: "方向", get: (row) => (higherIsBetter(row.metric) ? "越高越好" : "越低越好") },
    { key: "baseline", label: `基线 · ${baseline.run_id || ""}`, get: (row) => baseline.headline?.[row.metric] ?? "" },
  ];
  for (const run of (payload?.runs || []).filter((item) => item.run_id !== baseline.run_id)) {
    columns.push({ key: `${run.run_id}.value`, label: `${run.run_id} 值`, get: (row) => run.headline?.[row.metric] ?? "" });
    columns.push({ key: `${run.run_id}.delta`, label: `${run.run_id} 差分`, get: (row) => row.deltas?.[run.run_id] ?? "" });
  }
  return columns;
};

/**
 * 构造对比导出内容。
 * @param {any} payload /api/eval/compare 的载荷
 * @param {string[]} ids 当前参与对比的 run_id
 * @returns {{count: number, csv: () => string, markdown: () => string}}
 */
export function compareExport(payload, ids = []) {
  const records = deltaRecords(payload);
  return {
    count: records.length,
    csv: () => toCsv(deltaColumns(payload), records),
    markdown: () =>
      markdownDocument({
        title: "运行对比",
        meta: [
          ["基线", baselineOf(payload).run_id || "—"],
          ["参与运行", ids.join(", ") || "—"],
          ["指标数", num(records.length)],
        ],
        sections: [
          { heading: "参与运行", columns: runColumns(), records: payload?.runs || [] },
          { heading: "指标差分", columns: deltaColumns(payload), records },
        ],
      }),
  };
}
