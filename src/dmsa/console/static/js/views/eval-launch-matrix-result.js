// 发起评测：参数矩阵响应展示（已排队任务与被拒绝组合）。
// 契约：POST /api/eval/jobs/matrix 返回 {jobs, count, rejected, official_score, evaluation_type, badge}；
// rejected 的每一项都必须列出 params 与 error，绝不静默丢弃；口径徽章永远展示。

import { h } from "../dom.js";
import { num, shortId } from "../format.js";
import { dataTable } from "../components/table.js";
import { badge, officialBadge, statusBadge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";

/** 把参数对象压成一行 key=value 文本；非字符串值用 JSON 表示。 */
export function paramText(params) {
  const entries = Object.entries(params || {});
  if (!entries.length) return "—";
  return entries
    .map(([key, value]) => `${key}=${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(" · ");
}

const queueChip = (job) =>
  job.queue_position === null || job.queue_position === undefined
    ? null
    : badge(`排队 #${num(job.queue_position)}`, { kind: "info", dot: false });

const batchChip = (job) =>
  job.batch_id ? h("span", { class: "chip mono", title: job.batch_id }, shortId(job.batch_id, 12)) : "—";

/**
 * 渲染矩阵排队结果。
 * @param {{jobs?: any[], count?: number, rejected?: Array<{params?: any, error?: string}>,
 *          official_score?: null, evaluation_type?: string, badge?: string}} [response]
 * @returns {HTMLElement}
 */
export function matrixResult(response) {
  const data = response || {};
  const jobs = Array.isArray(data.jobs) ? data.jobs : [];
  const rejected = Array.isArray(data.rejected) ? data.rejected : [];
  return h(
    "div",
    { class: "stack" },
    h(
      "div",
      { class: "row-tight" },
      officialBadge(data),
      h("span", { class: "chip" }, `已排队 ${num(jobs.length)} 个任务`),
      h("span", { class: "chip" }, `被拒绝 ${num(rejected.length)} 个组合`),
    ),
    h("div", { class: "chart-title" }, "已排队任务"),
    jobs.length
      ? dataTable({
          dense: true,
          maxHeight: 240,
          rowKey: (job) => job.job_id,
          columns: [
            { key: "job_id", label: "任务", render: (job) => h("span", { class: "cell-id" }, job.job_id) },
            {
              key: "status",
              label: "状态",
              render: (job) => h("div", { class: "row-tight" }, statusBadge(job.status), queueChip(job)),
            },
            { key: "batch_id", label: "批次", render: batchChip },
            {
              key: "params",
              label: "参数",
              render: (job) =>
                h(
                  "span",
                  { class: "truncate", style: "max-width:320px;display:inline-block", title: paramText(job.params) },
                  paramText(job.params),
                ),
            },
          ],
          rows: jobs,
          empty: emptyState({ title: "没有任务入队" }),
        })
      : emptyState({ title: "没有任务入队", hint: "所有组合都被拒绝，详见下方列表。" }),
    h("div", { class: "chart-title" }, "被拒绝的组合"),
    rejected.length
      ? dataTable({
          dense: true,
          maxHeight: 240,
          rowKey: (item, index) => index,
          columns: [
            {
              key: "params",
              label: "参数",
              render: (item) =>
                h(
                  "span",
                  { class: "mono wrap-anywhere", title: JSON.stringify(item.params || {}) },
                  paramText(item.params),
                ),
            },
            {
              key: "error",
              label: "错误",
              render: (item) => h("span", { class: "mono wrap-anywhere" }, item.error || "—"),
            },
          ],
          rows: rejected,
          empty: emptyState({ title: "没有被拒绝的组合" }),
        })
      : emptyState({ title: "没有被拒绝的组合", hint: "全部组合都已入队。" }),
  );
}
