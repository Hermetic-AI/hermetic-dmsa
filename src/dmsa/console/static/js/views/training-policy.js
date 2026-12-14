// 策略进化视图：加载策略/事件/诊断/任务结果，渲染面板，并驱动进化、提案器比较与回滚。

import { h, replace, clear, qs } from "../dom.js";
import { api, abortScope, describeError } from "../api.js";
import { relative } from "../format.js";
import { skeleton } from "../components/skeleton.js";
import { openDialog } from "../components/drawer.js";
import { jsonView } from "../components/json.js";
import { toast } from "../components/toast.js";
import { statusBadge } from "../components/badge.js";
import { icon } from "../icons.js";
import { canWrite, canJob, canModel } from "../store.js";
import { loadScopeOptions, resolveScope, scopeField, syncQuery, errorAlert, noScopeState } from "./training-shared.js";
import { policyPanel, pipelinePanel, diagnosticsPanel, eventsPanel, taskPanel, actionsPanel } from "./training-policy-panels.js";

export const meta = { title: "策略进化", group: "训练", description: "RSI 版本、回放门禁与标注" };

export async function render(ctx) {
  const scope = abortScope();
  const state = { scope: "", events: [], job: null };
  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const toolbar = h("div", { class: "toolbar" });
  const bento = h("div", { class: "bento" });
  const pipelineBox = h("div", {});
  const jobBox = h("div", { class: "stack" });
  root.append(head, toolbar, bento);
  replace(bento, skeleton({ rows: 6, height: 96 }));

  const options = await loadScopeOptions(scope.signal);
  state.scope = resolveScope(ctx.query, options);

  const drawPipeline = () => replace(pipelineBox, pipelinePanel(state.events, state.job?.status === "running"));

  const drawJob = () => {
    const job = state.job;
    if (!job) return replace(jobBox);
    const running = job.status === "running";
    replace(
      jobBox,
      h(
        "div",
        { class: "row-tight" },
        running ? h("span", { class: "live-dot" }) : null,
        h("span", { class: "mono" }, job.name || job.job_id),
        statusBadge(job.status),
        h("span", { class: "muted" }, running ? "后台任务运行中，正在轮询任务状态" : `结束于 ${relative(job.finished_at)}`),
      ),
      job.error ? h("div", { class: "alert alert-bad" }, h("div", {}, `任务失败：${job.error}`)) : null,
      job.result ? jsonView(job.result, { maxHeight: 240 }) : null,
    );
  };

  const load = async () => {
    if (!state.scope) {
      replace(bento, noScopeState());
      return;
    }
    replace(bento, skeleton({ rows: 6, height: 96 }));
    try {
      const query = { scope: state.scope };
      const [policy, events, diagnostics, results] = await Promise.all([
        api.get("/api/rsi/policy", { query, signal: scope.signal }),
        api.get("/api/rsi/events", { query: { ...query, limit: 100 }, signal: scope.signal }),
        api.get("/api/rsi/diagnostics", { query, signal: scope.signal }),
        api.get("/api/rsi/task-results", { query, signal: scope.signal }),
      ]);
      state.events = events.items || [];
      clear(bento);
      bento.append(
        policyPanel(policy),
        pipelineBox,
        diagnosticsPanel(diagnostics),
        eventsPanel(state.events),
        taskPanel(results),
        actionsPanel({ jobBox, evolve, compare, rollback }),
      );
      drawPipeline();
      drawJob();
    } catch (error) {
      replace(bento, errorAlert(error));
    }
  };

  const watchJob = async (job) => {
    while (state.job?.status === "running" && root.isConnected && !scope.signal.aborted) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      if (!root.isConnected || scope.signal.aborted) return;
      try {
        state.job = await api.get(`/api/eval/jobs/${encodeURIComponent(job.job_id)}`, { signal: scope.signal });
      } catch (error) {
        state.job = { ...state.job, status: "failed", error: describeError(error) };
      }
      drawJob();
      drawPipeline();
    }
    if (!state.job || state.job.status === "running") return;
    toast(`任务 ${state.job.name || state.job.job_id} 已结束：${state.job.status}`, { kind: state.job.status === "succeeded" ? "ok" : "bad" });
    await load();
  };

  const launch = async (path, body, label) => {
    if (!canJob()) return;
    try {
      state.job = await api.post(path, body, { signal: scope.signal });
      toast(`已启动${label}后台任务`, { kind: "info" });
      drawJob();
      drawPipeline();
      watchJob(state.job);
    } catch (error) {
      toast(describeError(error), { kind: "bad" });
    }
  };

  const evolve = () => launch("/api/rsi/evolve", { scope: state.scope }, "策略进化");

  const compare = () => {
    const budget = Number(qs("#budget-replays")?.value);
    if (!Number.isInteger(budget) || budget < 2 || budget > 20) {
      toast("回放预算必须是 2 到 20 之间的整数", { kind: "warn" });
      return;
    }
    const models = canModel() && Boolean(qs("#compare-models")?.checked);
    launch("/api/rsi/meta-compare", { scope: state.scope, budget_replays: budget, models }, "提案器比较");
  };

  const doRollback = async (version) => {
    if (!canWrite()) return;
    try {
      await api.post("/api/rsi/rollback", { scope: state.scope, version }, { signal: scope.signal });
      toast(`已回滚到版本 ${version}`, { kind: "ok" });
      await load();
    } catch (error) {
      toast(describeError(error), { kind: "bad" });
    }
  };

  const rollback = () => {
    if (!canWrite()) return;
    const version = (qs("#rollback-version")?.value || "").trim();
    if (!version) {
      toast("请先填写要回滚到的版本", { kind: "warn" });
      return;
    }
    openDialog({
      title: "确认回滚策略版本",
      body: h(
        "div",
        { class: "stack" },
        h("p", {}, `将把 scope「${state.scope}」的活动策略切换到版本 ${version}。`),
        h("p", { class: "muted" }, "只接受该 scope 已存储在 rsi_versions 的版本；切换后检索立即生效，并写入 rollback 审计事件。"),
      ),
      footer: (close) => [
        h("button", { class: "btn btn-ghost", onclick: close }, "取消"),
        h("button", { class: "btn btn-danger", onclick: () => { close(); doRollback(version); } }, "确认回滚"),
      ],
    });
  };

  const drawToolbar = () =>
    replace(
      toolbar,
      scopeField(options, state.scope, (value) => {
        state.scope = value;
        syncQuery(ctx.path, { scope: value });
        drawToolbar();
        load();
      }),
      h("button", { class: "btn", onclick: () => load() }, icon("refresh", { size: 15 }), "刷新"),
      h("a", { class: "btn btn-ghost", href: `#/training/labeling?scope=${encodeURIComponent(state.scope)}` }, icon("labeling", { size: 15 }), "标注工作台"),
      h("a", { class: "btn btn-ghost", href: `#/training/sandbox?scope=${encodeURIComponent(state.scope)}` }, icon("sandbox", { size: 15 }), "策略沙箱"),
    );

  replace(
    head,
    h(
      "div",
      {},
      h("h1", {}, "策略进化"),
      h("p", { class: "lede" }, "闭环只在证据充分时前进：诊断 → 提案 → 回放门禁 → 任务门禁 → 激活或回滚。任一门禁不通过，活动策略保持不变。"),
    ),
  );
  drawToolbar();
  await load();
  return root;
}
