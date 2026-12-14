// 参数矩阵批次的自动汇总：一批任务全部结束后，按任务 out 反解 run_id，
// 自动调用 /api/eval/compare 拉取指标差分并在发起评测页渲染紧凑汇总。
// 口径仍是本地代理指标；完整对比与图表通过「在对比页打开」进入。

import { h, replace } from "../dom.js";
import { api } from "../api.js";
import { num, metricLabel, shortId } from "../format.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { officialBadge } from "../components/badge.js";

const TERMINAL = new Set(["succeeded", "failed", "cancelled"]);
const MAX_BATCH_RUNS = 8;

/** 从任务规范化参数 out（benchmarks/results/xxx.json）推导 run_id。 */
export function outputRunId(job) {
  const out = job?.params?.out;
  if (typeof out !== "string" || !out) return "";
  const name = out.split(/[\\/]/).pop() || "";
  return name.endsWith(".json") ? name.slice(0, -5) : "";
}

/** 按 batch_id 收集已结束且能定位产物的任务。 */
function readyBatches(jobs) {
  const groups = new Map();
  for (const job of jobs || []) {
    if (!job.batch_id || !TERMINAL.has(job.status)) continue;
    const runId = outputRunId(job);
    if (!runId) continue;
    const list = groups.get(job.batch_id) || [];
    list.push({ job, runId });
    groups.set(job.batch_id, list);
  }
  return groups;
}

function deltaText(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const number = Number(value);
  const sign = number > 0 ? "+" : "";
  return `${sign}${num(number, 4)}`;
}

/**
 * 创建批次汇总面板。
 * @param {{signal?: AbortSignal}} options
 * @returns {{node: HTMLElement, observe: (jobs: any[]) => void}}
 */
export function batchSummary({ signal } = {}) {
  const node = h("div", {});
  const seen = new Set();
  let currentBatch = "";

  const compareHref = (runIds) => `#/eval/compare?ids=${runIds.map(encodeURIComponent).join(",")}`;

  const renderLoading = (batchId, count) => {
    replace(
      node,
      panel({
        span: 12,
        title: "批次自动汇总",
        subtitle: `批次 ${shortId(batchId, 12)} · ${count} 个产物已结束，正在拉取指标差分`,
        body: skeleton({ rows: 4, height: 22 }),
      }),
    );
  };

  const renderResult = (batchId, runIds, payload) => {
    const runs = Array.isArray(payload?.runs) ? payload.runs : [];
    const deltas = payload?.deltas && typeof payload.deltas === "object" ? payload.deltas : {};
    const baseline = payload?.baseline || runIds[0];
    const others = runs.filter((run) => run.run_id !== baseline);
    const metrics = Object.keys(deltas).slice(0, 12);
    const headlineOf = (runId) => runs.find((run) => run.run_id === runId)?.headline || {};
    const columns = [
      { key: "metric", label: "指标", render: (row) => metricLabel(row.metric) },
      {
        key: "baseline",
        label: `基线 ${shortId(baseline, 14)}`,
        align: "right",
        render: (row) => num(headlineOf(baseline)[row.metric], 4),
      },
      ...others.map((run) => ({
        key: run.run_id,
        label: `${shortId(run.run_id, 14)} Δ`,
        align: "right",
        render: (row) => {
          const delta = deltas[row.metric]?.[run.run_id];
          const positive = Number(delta) > 0;
          const negative = Number(delta) < 0;
          return h(
            "span",
            { class: positive ? "num text-ok" : negative ? "num text-bad" : "num dim" },
            deltaText(delta),
          );
        },
      })),
    ];
    replace(
      node,
      panel({
        span: 12,
        title: "批次自动汇总",
        subtitle: `批次 ${shortId(batchId, 12)} · 基线 ${baseline} · 差分均为本地代理指标`,
        actions: h("a", { class: "btn btn-sm", href: compareHref(runIds) }, "在对比页打开"),
        body: [
          h("div", { class: "row-tight" }, officialBadge(payload)),
          metrics.length
            ? dataTable({
                dense: true,
                maxHeight: 360,
                columns,
                rows: metrics.map((metric) => ({ metric })),
                empty: emptyState({ title: "没有可比的公共指标" }),
              })
            : emptyState({
                title: "暂时没有公共指标",
                hint: "产物可能尚未被索引或指标键不一致；可在评测运行页手动选择两个运行对比。",
              }),
        ],
      }),
    );
  };

  const renderFailure = (batchId, runIds, message) => {
    replace(
      node,
      panel({
        span: 12,
        title: "批次自动汇总",
        subtitle: `批次 ${shortId(batchId, 12)}`,
        actions: h("a", { class: "btn btn-sm", href: compareHref(runIds) }, "在对比页打开"),
        body: h("div", { class: "alert alert-warn" }, h("div", {}, `自动对比暂不可用：${message}`)),
      }),
    );
  };

  const observe = (jobs) => {
    const batches = readyBatches(jobs);
    const candidates = Array.from(batches.entries())
      .filter(([batchId, list]) => list.length >= 2 && !seen.has(batchId))
      .sort((a, b) => {
        const last = (list) => Math.max(...list.map(({ job }) => Number(job.started_at) || 0));
        return last(b[1]) - last(a[1]);
      });
    if (!candidates.length) return;
    const [batchId, list] = candidates[0];
    seen.add(batchId);
    currentBatch = batchId;
    const runIds = Array.from(new Set(list.map(({ runId }) => runId))).slice(0, MAX_BATCH_RUNS);
    if (runIds.length < 2) return;
    renderLoading(batchId, runIds.length);
    api
      .get("/api/eval/compare", { query: { ids: runIds.join(",") }, signal })
      .then((payload) => {
        if (currentBatch !== batchId) return;
        renderResult(batchId, runIds, payload);
      })
      .catch((error) => {
        if (currentBatch !== batchId) return;
        renderFailure(batchId, runIds, error?.message || String(error));
      });
  };

  return { node, observe };
}
