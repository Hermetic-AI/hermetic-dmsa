// 策略进化视图的展示层：活动策略、流水线、诊断、事件、任务结果与动作面板。

import { h } from "../dom.js";
import { num, relative, datetime, truncate, metricValue } from "../format.js";
import { panel, kv } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { meter } from "../components/meter.js";
import { barChart } from "../charts/bar.js";
import { icon } from "../icons.js";
import { canWrite, canJob, canModel } from "../store.js";
import { warnAlert, kindLabel } from "./training-shared.js";

const EVENT_KINDS = {
  feedback_saved: ["反馈已保存", "info"],
  feedback_labeled: ["标签已写入", "info"],
  waiting_for_labels: ["等待标注", "warn"],
  evolution_started: ["进化开始", "info"],
  model_call: ["模型调用", "accent"],
  model_proposal: ["模型提案", "accent"],
  model_fallback: ["模型回退", "warn"],
  replay_passed: ["回放通过", "ok"],
  replay_rejected: ["回放拒绝", "bad"],
  task_gate_passed: ["任务门禁通过", "ok"],
  task_gate_rejected: ["任务门禁拒绝", "bad"],
  activated: ["已激活", "ok"],
  rollback: ["已回滚", "warn"],
  evolution_failed: ["进化失败", "bad"],
};

const STAGES = [
  { name: "诊断", kinds: { evolution_started: ["done", "诊断完成"], waiting_for_labels: ["active", "标注不足，等待更多标签"] } },
  { name: "提案", kinds: { model_proposal: ["done", "模型提案已生成"], model_fallback: ["done", "回退确定性候选"] } },
  { name: "回放门禁", kinds: { replay_passed: ["done", "门禁通过"], replay_rejected: ["failed", "门禁拒绝"] } },
  { name: "任务门禁", kinds: { task_gate_passed: ["done", "门禁通过"], task_gate_rejected: ["failed", "门禁拒绝"] } },
  { name: "激活 / 回滚", kinds: { activated: ["done", "已激活新版本"], rollback: ["done", "已回滚到指定版本"], evolution_failed: ["failed", "进化失败"] } },
];

export const eventBadge = (kind) => {
  const [text, tone] = EVENT_KINDS[kind] || [kind, "neutral"];
  return badge(text, { kind: tone, dot: false });
};

const fieldValue = (value) => (typeof value === "number" ? metricValue(value) : String(value ?? "—"));

const payloadText = (payload) => {
  const text = JSON.stringify(payload || {});
  return text === "{}" ? "—" : text;
};

export function policyPanel(policy) {
  const body = policy.policy || {};
  const fields = policy.fields || Object.keys(body);
  const active = policy.source === "active";
  return panel({
    span: 5,
    title: "活动策略",
    subtitle: policy.available
      ? active
        ? "来自 rsi_active 的已激活版本"
        : "尚未激活任何版本，回显记忆库默认策略"
      : "闭环表缺失：只能回显默认策略",
    actions: badge(active ? "已激活" : "默认策略", { kind: active ? "ok" : "neutral" }),
    body: [
      kv([
        ["版本", h("span", { class: "mono" }, policy.version || "—")],
        ["来源", policy.source || "—"],
        ["字段数", num(fields.length)],
      ]),
      kv(fields.map((name) => [name, h("span", { class: "num" }, fieldValue(body[name]))])),
      h("div", { class: "tag-list" }, fields.map((name) => h("span", { class: "chip" }, name))),
    ],
    foot: h("a", { class: "link", href: `#/training/sandbox?scope=${encodeURIComponent(policy.scope || "")}` }, "在策略沙箱里试改这个策略 →"),
  });
}

export function pipelinePanel(events, running) {
  const states = STAGES.map((stage) => {
    const hit = events.find((event) => stage.kinds[event.kind]);
    if (!hit) return { name: stage.name, state: "idle", meta: "尚无记录" };
    const [state, meta] = stage.kinds[hit.kind];
    return { name: stage.name, state, meta: `${meta} · ${relative(hit.created_at)}` };
  });
  if (running) {
    const next = states.find((item) => item.state !== "done");
    if (next) {
      next.state = "active";
      next.meta = "后台任务运行中";
    }
  }
  const stateClass = { done: "is-done", active: "is-active", failed: "is-failed" };
  return panel({
    span: 7,
    title: "进化流水线",
    subtitle: "状态取自最近一次审计事件；任一门禁不通过，策略保持不变",
    actions: running ? h("span", { class: "row-tight" }, h("span", { class: "live-dot" }), h("span", { class: "muted" }, "运行中")) : null,
    body: h(
      "div",
      { class: "pipeline" },
      states.map((item, index) =>
        h(
          "div",
          { class: ["stage", stateClass[item.state] || ""] },
          h("div", { class: "stage-index" }, String(index + 1)),
          h("div", { class: "stage-name" }, item.name),
          h("div", { class: "stage-meta" }, item.meta),
        ),
      ),
    ),
  });
}

export function diagnosticsPanel(diagnostics) {
  const feedback = diagnostics.feedback || {};
  const data = Object.entries(feedback).map(([kind, counts]) => ({ label: kind, value: Number(counts.failures || 0) }));
  return panel({
    span: 7,
    title: "失败诊断",
    subtitle: `已标注 ${num(diagnostics.labeled_traces)} 条轨迹；只集中在单一切片里的失败不会触发提案`,
    body: [
      data.length
        ? barChart({ data, height: 180, format: (v) => num(v) })
        : emptyState({ title: "没有反馈", hint: "先在标注工作台写入显式标签。" }),
      dataTable({
        dense: true,
        maxHeight: 240,
        columns: [
          { key: "kind", label: "失败类型", render: (row) => h("span", { class: "row-tight" }, badge(kindLabel(row.kind), { kind: "warn", dot: false }), h("span", { class: "mono dim" }, row.kind)) },
          { key: "failures", label: "失败", align: "right", render: (row) => num(row.failures) },
          { key: "success_counterexamples", label: "成功反例", align: "right", render: (row) => num(row.success_counterexamples) },
          { key: "slices", label: "切片数", align: "right", render: (row) => num(row.slices) },
        ],
        rows: diagnostics.diagnoses || [],
        empty: emptyState({ title: "没有达到提案门槛的诊断", hint: "至少需要跨 2 个切片的 2 次同类失败。" }),
      }),
    ],
  });
}

export function eventsPanel(events) {
  return panel({
    span: 7,
    title: "事件时间线",
    subtitle: `最近 ${num(events.length)} 条审计事件，最新在前`,
    flush: true,
    body: dataTable({
      dense: true,
      maxHeight: 360,
      columns: [
        { key: "created_at", label: "时间", render: (row) => h("span", { title: datetime(row.created_at) }, relative(row.created_at)) },
        { key: "kind", label: "事件", render: (row) => eventBadge(row.kind) },
        {
          key: "payload",
          label: "载荷",
          render: (row) =>
            h("span", { class: "mono truncate", style: "max-width:460px;display:inline-block", title: payloadText(row.payload) }, truncate(payloadText(row.payload), 120)),
        },
      ],
      rows: events,
      empty: emptyState({ title: "没有审计事件", hint: "触发进化或写入标签后这里会出现记录。" }),
    }),
  });
}

export function taskPanel(results) {
  const summary = results.summary || {};
  const total = Number(summary.total || 0);
  const rate = total ? Number(summary.success || 0) / total : 0;
  return panel({
    span: 5,
    title: "任务结果",
    subtitle: "由调用方如实上报；系统不会据此推断根因",
    body: [
      meter(rate, { kind: rate >= 0.6 ? "ok" : rate >= 0.3 ? "warn" : "bad", label: "任务成功率", showValue: true }),
      kv([
        ["任务总数", num(total)],
        ["成功", num(summary.success)],
        ["失败", num(summary.failure)],
      ]),
      results.available === false ? h("div", { class: "muted" }, "rsi_task_results 表不存在：尚未记录任何任务结果。") : null,
    ],
    foot: h("span", { class: "muted" }, "任务门禁要求候选策略保留每个已成功任务的已确认证据。"),
  });
}

export function actionsPanel(handlers) {
  const body = [];
  if (canJob()) {
    body.push(
      h(
        "div",
        { class: "row" },
        h("button", { class: "btn btn-primary", onclick: handlers.evolve }, icon("sparkles", { size: 15 }), "触发进化"),
        h("button", { class: "btn", onclick: handlers.compare }, icon("compare", { size: 15 }), "对比提案器"),
        h(
          "div",
          { class: "field", style: "max-width:150px" },
          h("label", { class: "field-label", for: "budget-replays" }, "回放预算"),
          h("input", { class: "input", id: "budget-replays", type: "number", min: 2, max: 20, value: 6 }),
        ),
        h(
          "label",
          { class: "check", title: canModel() ? "" : "模型提案器需要以 --allow-models 启动控制台后才能启用" },
          h("input", { type: "checkbox", id: "compare-models", disabled: !canModel() }),
          "包含模型提案器",
          canModel() ? null : h("span", { class: "muted" }, "（需 --allow-models）"),
        ),
      ),
    );
  } else {
    body.push(warnAlert("未开启后台任务", "需要 --allow-jobs 才能触发进化或比较提案器；当前只展示只读证据。"));
  }
  if (canWrite()) {
    body.push(
      h(
        "div",
        { class: "row" },
        h(
          "div",
          { class: "field", style: "max-width:280px" },
          h("label", { class: "field-label", for: "rollback-version" }, "回滚目标版本"),
          h("input", { class: "input mono", id: "rollback-version", placeholder: "rsi_versions 中的版本摘要" }),
        ),
        h("button", { class: "btn btn-danger", onclick: handlers.rollback }, icon("refresh", { size: 15 }), "回滚到版本"),
      ),
    );
  } else {
    body.push(warnAlert("未开启写操作", "需要 --allow-writes 才能回滚策略版本。"));
  }
  if (!canModel()) {
    body.push(warnAlert("未开启模型能力", "需要 --allow-models 才能在提案器比较中启用模型辅助提案器；当前只运行确定性提案器。"));
  }
  body.push(handlers.jobBox);
  return panel({
    span: 12,
    title: "动作",
    subtitle: "进化与提案器比较都在后台任务里执行；回滚只接受该 scope 已存储的版本",
    body,
  });
}
