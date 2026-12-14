// 发起评测视图：白名单模板表单、参数矩阵、参数校验、提交与任务面板挂载。

import { h, replace, clear } from "../dom.js";
import { api, abortScope, describeError } from "../api.js";
import { panel } from "../components/panel.js";
import { tabs } from "../components/tabs.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { toast } from "../components/toast.js";
import { icon } from "../icons.js";
import { canJob } from "../store.js";
import { evalHead, errorAlert, refreshButton } from "./eval-shared.js";
import { jobsSection } from "./eval-launch-jobs.js";
import { buildField, validate } from "./eval-launch-fields.js";
import { matrixSection } from "./eval-launch-matrix.js";
import { batchSummary } from "./eval-launch-batch.js";

export const meta = { title: "发起评测", group: "评测", description: "白名单模板、参数矩阵、任务状态与实时日志" };

export async function render(ctx) {
  const scope = abortScope();
  const state = { templates: [], templateKey: "", controls: {} };
  const root = h("div", { class: "stack" });
  const head = h("div", {});
  const bento = h("div", { class: "bento" });
  const formBox = h("div", { style: { "--span": "6" } });
  root.append(head, bento);
  replace(bento, skeleton({ rows: 6, height: 96 }));

  const batch = batchSummary({ signal: scope.signal });
  const jobs = jobsSection({
    signal: scope.signal,
    isActive: () => root.isConnected,
    onJobsChanged: (items) => batch.observe(items),
  });
  let matrix = null;

  const submit = async () => {
    if (!canJob()) return;
    const template = state.templates.find((item) => item.key === state.templateKey);
    if (!template) return;
    const params = {};
    for (const [key, read] of Object.entries(state.controls)) params[key] = read();
    const problem = validate(template, params);
    if (problem) {
      toast(problem, { kind: "warn" });
      return;
    }
    try {
      const snapshot = await api.post("/api/eval/jobs", { template: template.key, params }, { signal: scope.signal });
      toast(`已启动任务 ${snapshot.job_id}`, { kind: "ok" });
      jobs.resetLog(snapshot.job_id);
      await jobs.refresh();
      jobs.startPolling();
    } catch (error) {
      toast(describeError(error), { kind: "bad" });
    }
  };

  const selectTemplate = (key) => {
    state.templateKey = key;
    drawForm();
    matrix?.redraw();
  };

  const drawForm = () => {
    const template = state.templates.find((item) => item.key === state.templateKey);
    if (!template) {
      replace(formBox, panel({ span: 6, title: "评测模板", body: emptyState({ title: "没有可用模板", hint: "白名单模板清单为空。" }) }));
      return;
    }
    state.controls = {};
    const fields = Object.entries(template.options || {}).map(([key, spec]) => {
      const field = buildField(key, spec);
      state.controls[key] = field.read;
      return field.node;
    });
    replace(
      formBox,
      panel({
        span: 6,
        title: "评测模板",
        subtitle: `${template.description} · python -m ${template.module}`,
        actions: tabs({
          items: state.templates.map((item) => ({ id: item.key, label: item.title })),
          active: state.templateKey,
          onChange: selectTemplate,
        }),
        body: [
          h("div", { class: "form-grid" }, fields),
          canJob()
            ? h(
                "div",
                { class: "row" },
                h("button", { class: "btn btn-primary", onclick: submit }, icon("play", { size: 15 }), "启动评测"),
                h("span", { class: "muted" }, "同一时间只允许一个任务；argv 由白名单模板构造，前端无法注入命令。"),
              )
            : h(
                "div",
                { class: "alert alert-warn" },
                h("div", {}, "任务能力未开启：控制台未以 --allow-jobs 启动，无法发起评测。模板与参数仅供查看。"),
              ),
        ],
      }),
    );
  };

  let catalog;
  try {
    catalog = await api.get("/api/eval/templates", { signal: scope.signal });
  } catch (error) {
    replace(
      head,
      evalHead({ title: "发起评测", lede: "无法读取模板清单。", payload: null, actions: [refreshButton(() => ctx.refresh())] }),
    );
    replace(bento, errorAlert(error));
    return root;
  }
  state.templates = catalog.templates || [];
  state.templateKey = state.templates[0]?.key || "";

  replace(
    head,
    evalHead({
      title: "发起评测",
      lede: "只能运行白名单模板；argv 完全由后端构造，前端无法注入任何命令、模型或密钥参数。",
      payload: catalog,
      actions: [h("a", { class: "btn", href: "#/eval/runs" }, "查看产物"), refreshButton(() => ctx.refresh())],
    }),
  );

  matrix = matrixSection({
    templates: state.templates,
    templateKey: state.templateKey,
    signal: scope.signal,
    onTemplateChange: selectTemplate,
    onQueued: async (queued) => {
      jobs.resetLog(queued[0]?.job_id);
      await jobs.refresh();
      jobs.startPolling();
    },
  });

  clear(bento);
  bento.append(formBox, matrix.node, ...jobs.nodes, batch.node);
  drawForm();
  await jobs.refresh();
  jobs.startPolling();
  return root;
}
