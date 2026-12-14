// 逐任务行的当前页导出构造：分页数据只导出当前页，并在文件名、提示与正文里说明。

import { num } from "../format.js";
import { markdownDocument, toCsv } from "./eval-export.js";
import { orderedKeys } from "./eval-detail-rows-cells.js";

/**
 * 构造逐任务行导出内容。
 * @param {{runId: string, items: any[], page: number, pages: number, total: number,
 *          filterText: () => string, rowIndexOf: (index: number) => number | null}} options
 * @returns {{count: number, hint: string, csv: () => string, markdown: () => string}}
 */
export function rowsExport({ runId, items, page, pages, total, filterText, rowIndexOf }) {
  const columns = [
    // 行序取后端给的未筛选行号（row_index），带筛选时同样准确。
    { key: "row_index", label: "行序", get: (row, index) => rowIndexOf(index) },
    ...orderedKeys(items).map((key) => ({ key, label: key })),
  ];
  const pageNote = `第 ${page} / ${pages} 页 · 共 ${num(total)} 行`;
  return {
    count: items.length,
    hint: `仅导出当前页（${pageNote}）`,
    csv: () => toCsv(columns, items),
    markdown: () =>
      markdownDocument({
        title: `运行 ${runId} · 逐任务行`,
        meta: [
          ["分页", `仅导出当前页：${pageNote}（本页 ${items.length} 行）`],
          ["筛选", filterText()],
        ],
        sections: [{ heading: "当前页任务行", columns, records: items }],
      }),
  };
}
