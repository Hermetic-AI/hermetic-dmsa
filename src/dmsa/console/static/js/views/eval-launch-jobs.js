// 发起评测：任务列表、实时日志增量拉取、轮询与取消。

import { h, replace } from "../dom.js";
import { api, describeError } from "../api.js";
import { num, datetime, relative, duration, shortId } from "../format.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge, statusBadge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { jsonView } from "../components/json.js";
import { toast } from "../components/toast.js";
import { canJob } from "../store.js";
import { errorAlert, refreshButton } from "./eval-shared.js";

const POLL_MS = 1500;
const LOG_LIMIT = 20000;
// 排队与运行中的任务都需要继续轮询：队列按并发 1 串行推进。
const ACTIVE_STATUSES = new Set(["running", "queued"]);
const isActiveJob = (job) => ACTIVE_STATUSES.has(job.status);

/**
 * 构造任务列表与日志面板。
 * @param {{signal: AbortSignal, isActive: () => boolean,
 *          onJobsChanged?: (jobs: any[]) => void}} options
 * @returns {{nodes: HTMLElement[], refresh: () => Promise<void>, startPolling: () => void, resetLog: (jobId?: string) => void}}
 */
export function jobsSection({ signal, isActive, onJobsChanged }) {
  const state = { jobs: [], selectedJob: "", offset: 0, log: "" };
  const jobsBox = h("div", {});
  const logBox = h("pre", { class: "code max-h-360" });
  const logHead = h("div", { class: "row-tight" });
  const logBody = h("div", { class: "stack" });
  const logPanel = panel({
    span: 12,
    title: "任务日志",
    subtitle: `排队与运行中每 ${POLL_MS / 1000} 秒刷新`,
    actions: logHead,
    body: logBody,
  });
  let timer = null;

  const stopPolling = () => {
    if (timer) clearTimeout(timer);
    timer = null;
  };

  const drawLog = () => {
    const job = state.jobs.find((item) => item.job_id === state.selectedJob);
    replace(
      logHead,
      job
        ? h(
            "div",
            { class: "row-tight" },
            job.status === "running" ? h("span", { class: "live-dot" }) : null,
            h("span", { class: "mono" }, job.job_id),
            statusBadge(job.status),
          )
        : h("span", { class: "dim" }, "未选择任务"),
      h("span", { class: "push" }),
      job?.log_available ? h("span", { class: "dim" }, `已读 ${num(state.offset)} 字节`) : null,
    );
    replace(
      logBody,
      job
        ? [
            h(
              "div",
              { class: "stack" },
              h("div", { class: "chart-title" }, "argv"),
              h("pre", { class: "code" }, ["python", ...(job.argv || [])].join(" ")),
            ),
            h("div", { class: "stack" }, h("div", { class: "chart-title" }, "参数"), jsonView(job.params || {}, { maxHeight: 240 })),
            h(
              "div",
              { class: "stack" },
              h("div", { class: "chart-title" }, "日志"),
              job.status === "queued" ? h("div", { class: "dim" }, "任务仍在排队，启动后才会产生日志。") : null,
              logBox,
            ),
            job.error ? h("div", { class: "alert alert-bad" }, h("div", {}, job.error)) : null,
          ]
        : emptyState({ title: "没有日志", hint: "启动任务或点击任务行后查看实时输出。" }),
    );
  };

  const pumpLog = async () => {
    const job = state.jobs.find((item) => item.job_id === state.selectedJob);
    if (!job || !job.log_available) return;
    try {
      const chunk = await api.get(`/api/eval/jobs/${encodeURIComponent(job.job_id)}/log`, {
        query: { offset: state.offset, limit: LOG_LIMIT },
        signal,
      });
      state.offset = Number(chunk.offset ?? state.offset);
      if (chunk.text) {
        state.log += chunk.text;
        logBox.textContent = state.log;
        logBox.scrollTop = logBox.scrollHeight;
      }
      drawLog();
    } catch (error) {
      logBox.textContent = `${state.log}\n[日志读取失败] ${describeError(error)}`;
    }
  };

  const selectJob = (jobId) => {
    resetLog(jobId);
    drawJobs();
    drawLog();
    pumpLog();
  };

  const cancel = async (jobId) => {
    try {
      await api.post(`/api/eval/jobs/${encodeURIComponent(jobId)}/cancel`, undefined, { signal });
      toast("已请求取消任务", { kind: "warn" });
      await refresh({ quiet: true });
    } catch (error) {
      toast(describeError(error), { kind: "bad" });
    }
  };

  const drawJobs = () => {
    replace(
      jobsBox,
      panel({
        span: 12,
        title: "任务列表",
        subtitle: "按启动时间倒序；点击行查看日志",
        actions: refreshButton(() => refresh()),
        flush: true,
        body: dataTable({
          dense: true,
          maxHeight: 360,
          rowKey: (job) => job.job_id,
          selectedKey: state.selectedJob,
          onRowClick: (job) => selectJob(job.job_id),
          columns: [
            {
              key: "name",
              label: "模板",
              render: (job) => h("div", {}, h("div", {}, job.name || "—"), h("div", { class: "cell-id" }, job.job_id)),
            },
            {
              key: "status",
              label: "状态",
              render: (job) =>
                h(
                  "div",
                  { class: "row-tight" },
                  statusBadge(job.status),
                  job.status === "running" ? h("span", { class: "live-dot" }) : null,
                  job.queue_position === null || job.queue_position === undefined
                    ? null
                    : badge(`排队 #${num(job.queue_position)}`, { kind: "info", dot: false }),
                ),
            },
            {
              key: "batch_id",
              label: "批次",
              render: (job) =>
                job.batch_id
                  ? h("span", { class: "chip mono", title: job.batch_id }, shortId(job.batch_id, 12))
                  : h("span", { class: "dim" }, "—"),
            },
            {
              key: "started_at",
              label: "启动时间",
              render: (job) => h("span", { title: datetime(job.started_at) }, relative(job.started_at)),
            },
            {
              key: "elapsed",
              label: "耗时",
              align: "right",
              render: (job) =>
                job.status === "queued"
                  ? h(
                      "span",
                      { class: "num dim" },
                      `等待 ${duration(Date.now() - (job.queued_at || job.started_at) * 1000)}`,
                    )
                  : h(
                      "span",
                      { class: "num" },
                      duration((job.finished_at ? job.finished_at * 1000 : Date.now()) - job.started_at * 1000),
                    ),
            },
            {
              key: "exit_code",
              label: "退出码",
              align: "right",
              render: (job) => (job.exit_code === null || job.exit_code === undefined ? "—" : num(job.exit_code)),
            },
            {
              key: "actions",
              label: "",
              className: "col-actions",
              render: (job) =>
                h(
                  "div",
                  { class: "row-tight" },
                  h(
                    "button",
                    {
                      class: "btn btn-sm btn-ghost",
                      onclick: (event) => {
                        event.stopPropagation();
                        selectJob(job.job_id);
                      },
                    },
                    "日志",
                  ),
                  (job.status === "running" || job.status === "queued") && canJob()
                    ? h(
                        "button",
                        {
                          class: "btn btn-sm btn-danger",
                          onclick: (event) => {
                            event.stopPropagation();
                            cancel(job.job_id);
                          },
                        },
                        "取消",
                      )
                    : null,
                ),
            },
          ],
          rows: state.jobs,
          empty: emptyState({ title: "还没有任务", hint: "选择模板并启动后，任务会出现在这里。" }),
        }),
        foot: h(
          "span",
          { class: "muted" },
          `共 ${num(state.jobs.length)} 个任务 · 排队中 ${num(state.jobs.filter((job) => job.status === "queued").length)} 个`,
        ),
      }),
    );
  };

  const refresh = async ({ quiet = false } = {}) => {
    if (!quiet) replace(jobsBox, panel({ span: 12, title: "任务列表", body: skeleton({ rows: 4, height: 22 }) }));
    try {
      const data = await api.get("/api/eval/jobs", { signal });
      state.jobs = data.jobs || [];
      if (!state.selectedJob && state.jobs.length) state.selectedJob = state.jobs[0].job_id;
      drawJobs();
      drawLog();
      if (typeof onJobsChanged === "function") onJobsChanged(state.jobs);
    } catch (error) {
      replace(jobsBox, panel({ span: 12, title: "任务列表", body: errorAlert(error) }));
    }
  };

  const poll = async () => {
    timer = null;
    if (!isActive()) return;
    await refresh({ quiet: true });
    await pumpLog();
    if (state.jobs.some(isActiveJob)) timer = setTimeout(poll, POLL_MS);
  };

  const startPolling = () => {
    stopPolling();
    if (state.jobs.some(isActiveJob)) timer = setTimeout(poll, POLL_MS);
  };

  const resetLog = (jobId) => {
    if (jobId) state.selectedJob = jobId;
    state.offset = 0;
    state.log = "";
    logBox.textContent = "";
  };

  return { nodes: [jobsBox, logPanel], refresh, startPolling, resetLog };
}
