import { h, replace } from "../dom.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import {
  head,
  client,
  link,
  field,
  option,
  proxy,
  score,
  utc,
  dateText,
  failure,
  target,
  isPreviewMode,
  previewBanner,
} from "./experiment-contracts.js";
import { readDemoState, demoResults } from "./experiment-preview.js";

export async function render(ctx) {
  const ctrl = new AbortController(),
    api = client(ctrl.signal),
    demo = isPreviewMode(ctx);
  const content = h("div", { class: "stack" }, skeleton({ rows: 4 }));
  const root = h(
    "div",
    { class: "stack" },
    head(
      "指标榜单",
      "按同一次实验的有效判分排名。未启用统一判分时按 F1 排名。",
      demo ? null : previewBanner(ctx, "/leaderboards"),
      link("发起对比评测", target(ctx, "/runs?new=1")),
    ),
    demo ? previewBanner(ctx, "/leaderboards") : null,
    content,
    proxy(),
  );

  root.destroy = () => ctrl.abort();
  try {
    const state = demo ? readDemoState() : null;
    const experiments = (demo ? state.experiments : (await api.list()).items || [])
      .filter((x) => x.status === "completed")
      .sort((a, b) => utc(b.created_at) - utc(a.created_at));
    const datasets = demo ? state.datasets : (await api.datasets()).registered || [];
    const names = new Map(datasets.map((d) => [d.id, d.name]));
    if (!experiments.length) {
      replace(
        content,
        emptyState({ title: "暂无完整的评测结果", hint: "完成评测后，可在这里按切片查看项目排名。" }),
      );
      return root;
    }
    const ds = h(
      "select",
      { class: "select", onchange: choose },
      [...new Set(experiments.map((e) => e.dataset_id))].map((id) =>
        option(id, names.get(id) || id, id === ctx.query.dataset),
      ),
    );
    const split = h("select", { class: "select", onchange: chooseExperiment });
    const evaluation = h("select", { class: "select", onchange: load });
    function chooseExperiment() {
      const entries = experiments.filter((x) => x.dataset_id === ds.value && x.split_name === split.value);
      replace(
        evaluation,
        entries.map((x) => option(x.id, x.name + " · " + dateText(x.created_at))),
      );
      load();
    }
    const board = h("div");
    replace(
      content,
      h(
        "div",
        { class: "xp-controls" },
        field("数据集", ds),
        field("固定切片", split),
        field("冻结实验", evaluation),
      ),
      board,
    );
    let generation = 0;
    function choose() {
      replace(
        split,
        [...new Set(experiments.filter((x) => x.dataset_id === ds.value).map((x) => x.split_name))].map(
          (name) => option(name, name, ds.value === ctx.query.dataset && name === ctx.query.split),
        ),
      );
      chooseExperiment();
    }
    async function load() {
      const token = ++generation,
        latest = new Map();
      const entries = experiments.filter((x) => x.id === evaluation.value);
      replace(board, skeleton({ rows: 4 }));
      try {
        for (const exp of entries) {
          if (token !== generation || ctrl.signal.aborted) return;
          if (exp.runs.every((run) => latest.has(run.system_id))) continue;
          const rows = demo ? demoResults(exp).summary : (await api.compare(exp.id)).items;
          for (const row of rows)
            if (
              !row.diagnostic &&
              row.evaluation?.reviewed !== false &&
              !latest.has(row.system_id) &&
              row.total > 0 &&
              row.completed === row.total &&
              Number.isFinite(row.f1)
            ) {
              latest.set(row.system_id, { ...row, exp });
            }
        }
        if (token !== generation) return;
        const key = [...latest.values()].every((x) => Number.isFinite(x.judge)) ? "judge" : "f1";
        const rows = [...latest.values()].sort((a, b) => b[key] - a[key]);
        replace(
          board,
          panel({
            title: "项目排名",
            subtitle:
              "限同一次完整实验 · 不含人工上界和待审题 · 按 " + (key === "judge" ? "Judge" : "F1") + " 排序",
            body: dataTable({
              rows,
              columns: [
                { key: "rank", label: "排名", render: (x) => rows.findIndex((r) => r[key] === x[key]) + 1 },
                { key: "name", label: "记忆项目", render: (x) => h("strong", {}, x.name) },
                { key: "total", label: "样本数", align: "right" },
                { key: "f1", label: "F1", align: "right", render: (x) => score(x.f1) },
                { key: "judge", label: "Judge", align: "right", render: (x) => score(x.judge) },
                ...["p50_ms", "p95_ms"].map((key) => ({
                  key,
                  label: key.split("_")[0].toUpperCase(),
                  align: "right",
                  render: (x) => (Number.isFinite(x[key]) ? x[key].toFixed(1) + " ms" : "—"),
                })),
                { key: "time", label: "实验时间", render: (x) => dateText(x.exp.created_at) },
                {
                  key: "report",
                  label: "操作",
                  render: (x) =>
                    link("查看报告", target(ctx, "/runs/" + encodeURIComponent(x.exp.id) + "/compare")),
                },
              ],
            }),
          }),
        );
      } catch (e) {
        if (token === generation) replace(board, failure(e));
      }
    }
    choose();
  } catch (e) {
    replace(content, failure(e));
  }
  return root;
}
