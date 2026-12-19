import { monitor, statusText, busy } from "./system-health.js";
import { profileSummary } from "./retrieval.js";
import { h, replace } from "../dom.js";
import { panel, stat } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { openDialog, closeDialog } from "../components/drawer.js";
import { canJob, canModel } from "../store.js";
import { meter } from "../components/meter.js";
import {
  head,
  button,
  field,
  integer,
  input,
  option,
  failure,
  proxy,
  client,
  runSystemName,
  active,
  datasetList,
  ready,
  target,
  previewBanner,
  encodeId,
  dateText,
  stateBadge,
  link,
  plus,
  isPreviewMode,
} from "./experiment-contracts.js";

import { readDemoState, writeDemoState } from "./experiment-preview.js";
export const meta = { title: "评测与观测", group: "评测", icon: "runs" };

export async function render(ctx) {
  const scope = new AbortController();
  const apiClient = client(scope.signal);
  const body = h("div", { class: "stack" }, skeleton({ rows: 5 }));
  const preview = isPreviewMode(ctx);
  const root = h(
    "div",
    { class: "stack" },
    head(
      "评测与观测",
      "用相同的问题比较记忆项目，追踪每道题的召回与回答。",

      preview ? null : link("差旅示例", "/runs?preview=1"),
      button(plus("发起对比评测"), () => wizard(), true, {
        disabled: !preview && !canJob(),
      }),
    ),
    preview ? previewBanner(ctx, "/runs") : null,
    body,
    preview
      ? null
      : h(
          "div",
          { class: "xp-controls" },
          h("span", { class: "muted" }, "原有评测工具"),
          link("模板评测", "/eval/launch"),
          link("历史评测", "/eval/runs"),
          link("运行对比", "/eval/compare"),
          link("历史榜单", "/eval/leaderboard"),
        ),
    proxy(),
  );
  root.destroy = () => scope.abort();
  let datasets = [];
  let list = [];

  function draw(error = null) {
    if (error || !list.length) {
      const steps = [
        ["01", "选择数据集", "查看差旅对话和参考答案，固定一组测试题。", "数据集中心", "/datasets"],
        ["02", "接入记忆项目", "设置 Mem0、Memobase 或 DMSA，运行连接测试。", "记忆项目", "/systems"],
        [
          "03",
          "对比实验结果",
          "查看各项目的召回、回答与检索耗时。",
          "查看示例报告",
          "/runs/preview-travel-01/compare?preview=1",
        ],
      ];
      replace(
        body,
        panel({
          title: "开始第一次对比评测",
          subtitle: "同一批问题，每个项目独立作答。",
          body: h(
            "div",
            { class: "xp-run-grid" },
            steps.map(([index, title, note, label, href]) =>
              h(
                "div",
                { class: "xp-run-card xp-guide" },
                h("span", { class: "xp-system-mark" }, index),
                h("strong", {}, title),
                h("p", { class: "muted" }, note),
                link(label, href),
              ),
            ),
          ),
        }),
        error
          ? h(
              "div",
              { class: "xp-demo-banner" },
              failure(error, "实验记录暂时无法加载。"),
              button("重新加载", ctx.refresh),
            )
          : null,
      );
      return;
    }
    const names = new Map(datasets.map((item) => [item.id, item.name]));
    const running = list.filter((item) => active(item.status));
    const failed = list.filter((item) => item.runs.some((run) => run.progress?.failed > 0));
    const stats = h(
      "div",
      { class: "xp-stats" },
      stat({ label: "总实验", value: list.length }),
      stat({ label: "进行中", value: running.length }),
      stat({
        label: "已完成",
        value: list.filter((item) => item.status === "completed").length,
      }),
      stat({ label: "有失败项", value: failed.length }),
    );
    const search = input("", {
      type: "search",
      placeholder: "搜索实验、数据集、项目",
      oninput: paintRows,
    });
    const stateFilter = h(
      "select",
      { class: "select", "aria-label": "按状态筛选", onchange: paintRows },
      option("", "全部状态"),
      option("running", "运行中"),
      option("completed", "已完成"),
      option("failed", "有失败项"),
    );
    const records = h("div");
    function paintRows() {
      const query = search.value.trim().toLowerCase();
      const rows = list.filter((experiment) => {
        const statusMatch =
          !stateFilter.value ||
          (stateFilter.value === "failed"
            ? failed.includes(experiment)
            : stateFilter.value === "running"
              ? running.includes(experiment)
              : experiment.status === stateFilter.value);
        const text = [
          experiment.name,
          names.get(experiment.dataset_id),
          experiment.dataset_id,
          experiment.split_name,
          ...experiment.runs.map(runSystemName),
        ]
          .join(" ")
          .toLowerCase();
        return statusMatch && text.includes(query);
      });
      replace(records, renderRows(rows));
    }
    function renderRows(rows) {
      return dataTable({
        rows,
        rowKey: "id",
        onRowClick: (experiment) =>
          ctx.navigate("/runs/" + encodeId(experiment.id) + (preview ? "?preview=1" : "")),
        columns: [
          {
            key: "name",
            label: "实验",
            render: (experiment) =>
              h(
                "div",
                {},
                h("strong", {}, experiment.name),
                experiment.demo || preview ? h("span", { class: "xp-demo-tag" }, "演示") : null,
              ),
          },
          {
            key: "dimension",
            label: "数据集 · 切片",
            render: (experiment) =>
              (names.get(experiment.dataset_id) || experiment.dataset_id) + " / " + experiment.split_name,
          },
          {
            key: "systems",
            label: "项目",
            render: (experiment) => experiment.runs.map(runSystemName).join(" · "),
          },
          {
            key: "status",
            label: "状态",
            render: (experiment) => stateBadge(experiment.status),
          },
          {
            key: "progress",
            label: "完成度",
            render: (experiment) => {
              const total = experiment.runs.reduce((sum, run) => sum + (run.progress?.total || 0), 0);
              const complete = experiment.runs.reduce(
                (sum, run) => sum + (run.progress?.completed || 0) + (run.progress?.failed || 0),
                0,
              );
              return total
                ? meter(complete / total, {
                    label: complete + " / " + total,
                  })
                : "—";
            },
          },
          {
            key: "report",
            label: "操作",
            render: (x) =>
              button("对比报告", (e) => {
                e.stopPropagation();
                ctx.navigate("/runs/" + encodeId(x.id) + "/compare" + (preview ? "?preview=1" : ""));
              }),
          },
          {
            key: "created_at",
            label: "创建时间",
            render: (experiment) => dateText(experiment.created_at),
          },
        ],
        empty: emptyState({
          title: "没有符合条件的实验",
          hint: "可以调整状态或关键词。",
        }),
      });
    }
    replace(
      body,
      stats,
      panel({
        title: "实验记录",
        subtitle: "所有记录各自绑定数据集与固定切片，可进入观测详情或横向报告。",
        actions: h("div", { class: "xp-controls" }, search, stateFilter),
        body: records,
      }),
    );
    paintRows();
  }

  try {
    if (preview) {
      const state = readDemoState();
      datasets = state.datasets;
      list = state.experiments;
      draw();
    } else {
      const [response, data] = await Promise.all([apiClient.list(), apiClient.datasets()]);
      list = response.items || [];
      datasets = datasetList(data);
      draw();
    }
  } catch (error) {
    if (error.name === "AbortError") return root;
    list = [];
    datasets = [];
    draw(error);
  }

  if (!scope.signal.aborted && ctx.query.new === "1") wizard();

  return root;

  function wizard() {
    return openWizard(apiClient, ctx, scope.signal, preview);
  }
}

async function openWizard(apiClient, ctx, signal, preview) {
  const steps = h("div", { class: "xp-steps" });
  const form = h("div", { class: "xp-form" }, skeleton({ rows: 3 }));
  const notice = h("div", { "aria-live": "polite" });
  const body = h("div", { class: "stack xp-wizard" }, steps, form, notice);
  let step = 0;
  let datasets = [];
  let systems = [],
    loaded = preview;
  let current;
  let split;
  const experimentName = input("", { placeholder: "默认使用数据集与切片名称" });
  const judge = h(
    "select",
    { class: "select", "aria-label": "评测指标" },
    option("", "F1 · 检索延迟 · Tokens"),
    option("exact_match", "F1 + 精确匹配准确率"),
    h("option", { value: "model", disabled: !canModel() }, "F1 + 模型裁判"),
  );
  const answerModel = input("", {
    placeholder: "填 @gateway 使用网关回答模型",
    disabled: !canModel(),
  });
  const judgeModel = input("", {
    placeholder: "填 @gateway 使用网关裁判模型",
    disabled: !canModel(),
  });
  const concurrency = integer(1, 1, 32);
  const seedInput = input("", {
    readonly: true,
    "aria-label": "数据集切片 seed",
  });

  const footerNode = h("div", { class: "xp-wizard-footer" });
  let back;
  let next;

  const watch = preview
    ? null
    : monitor(
        apiClient,
        signal,
        () => systems,
        syncStatuses,
        () => body.isConnected && !!body.closest("#dialog.is-open"),
      );
  const chosenItems = () => systems.filter((x) => x.selected);
  const valid = (x) => x.topK.checkValidity() && ready(x.system) && !busy(x.system);
  const missing = () => chosenItems().filter((x) => !valid(x) && !busy(x.system));
  const hint = h("small", { class: "muted", "aria-live": "polite" });
  const verify = button("验证所选", () => {
    const list = missing();
    if (list.some((x) => !x.topK.reportValidity())) return;
    if (preview) {
      for (const x of list) x.system.demo_health = "preview_ready";
      writeDemoState(readDemoState());
      drawStep();
    } else if (
      list.length &&
      window.confirm(
        "完整测试可能调用模型、写入并清理临时记忆。确认测试 " +
          list.map((x) => x.system.name).join("、") +
          "？",
      )
    )
      watch.verify(list);
  });
  function syncStatuses() {
    if (!step) return;
    for (const x of systems) {
      if (!x.label) continue;
      x.label.className = valid(x) ? "xp-system-health" : "xp-warn";
      x.label.textContent = preview ? (valid(x) ? "已就绪" : "待验证") : statusText(x.system);
    }
    const todo = missing(),
      selected = chosenItems(),
      waiting = selected.filter((x) => !valid(x));
    verify.disabled = !todo.length || (!preview && !canJob());
    verify.textContent = "验证所选缺项 (" + todo.length + ")";
    hint.textContent = waiting.length
      ? "等待验证 · " +
        waiting.map((x) => x.system.name + " " + (preview ? "" : statusText(x.system))).join("、") +
        (step === 2 ? "。可返回上一步重试。" : "")
      : "已就绪 " + selected.length + " 项";
    if (!back.disabled)
      next.disabled = !selected.length || (step === 2 && (waiting.length > 0 || (!preview && !canJob())));
  }

  function paintStep() {
    replace(
      steps,
      ...["数据与切片", "记忆项目", "评测规则"].map((label, index) =>
        h(
          "div",
          {
            class: ["xp-step", index === step ? "is-active" : "", index < step ? "is-done" : ""],
          },
          h("span", {}, index < step ? "✓" : "0" + (index + 1)),
          h("strong", {}, label),
        ),
      ),
    );
  }

  function paintFooter() {
    if (!back) {
      back = button("取消", () => {
        if (step) {
          step -= 1;
          drawStep();
        } else closeDialog();
      });
      next = button("下一步", advance, true);
    }
    back.textContent = step === 0 ? "取消" : "上一步";
    next.textContent = step === 2 ? (preview ? "启动模拟评测" : "启动评测") : "下一步";
    replace(footerNode, back, next);
  }

  paintFooter();
  paintStep();
  next.disabled = true;
  openDialog({
    title: "发起对比评测",
    subtitle: preview ? "前端预览 · 示例结果不会写入服务器" : "选择固定评测集，组合记忆项目与统一评测规则",
    body,
    footer: footerNode,
    width: 640,
  });
  try {
    const state = preview ? readDemoState() : null;
    datasets = preview ? state.datasets : datasetList(await apiClient.datasets());
    if (preview) {
      systems = state.systems.map((system) => ({
        system,
        selected: system.demo_health === "preview_ready",
        topK: integer(system.default_params?.top_k ?? 5, 1, 1000),
      }));
    }
    current = datasets.find((item) => item.id === ctx.query.dataset) || datasets[0];
    split = current?.splits.find((item) => item.name === ctx.query.split) || current?.splits[0];
  } catch (error) {
    replace(form, failure(error, "暂时无法读取数据集。"), link("查看数据集中心", "/datasets"));
    return;
  }
  if (!signal.aborted) drawStep();

  function drawStep() {
    paintStep();
    paintFooter();
    replace(notice);
    if (step === 0) {
      const dataset = h(
        "select",
        {
          class: "select",
          onchange: () => {
            current = datasets.find((item) => item.id === dataset.value);
            split = current?.splits?.[0];
            drawStep();
          },
        },
        datasets.length
          ? datasets.map((item) => option(item.id, item.name, item.id === current?.id))
          : option("", "请先注册评测集"),
      );
      const splitSelect = h(
        "select",
        {
          class: "select",
          disabled: !current?.splits?.length,
          onchange: () => {
            split = current.splits.find((item) => item.name === splitSelect.value);
            drawStep();
          },
        },
        current?.splits?.length
          ? current.splits.map((item) =>
              option(item.name, item.name + " · " + item.count + " 条样本", item.name === split?.name),
            )
          : option("", "该数据集还没有切片"),
      );
      next.disabled = !split;
      replace(
        form,
        field("数据集", dataset, "当前已注册的本地记忆评测集。"),
        field("固定切片", splitSelect, "Seed 和样本数已在切片中固定。"),
        current && split
          ? h(
              "div",
              { class: "xp-dimension" },
              h("span", { class: "xp-kicker" }, "本次比较维度"),
              h("strong", {}, current.name),
              h("span", {}, "/"),
              h("strong", {}, split.name),
              h("span", { class: "mono dim" }, split.count + " 条 · seed " + (split.seed ?? "全量")),
            )
          : emptyState({
              title: "选择一份数据集切片",
              hint: "要先注册数据集并创建可复用的切片。",
              action: link(
                "打开数据集中心",
                target(ctx, current ? "/datasets/" + encodeId(current.id) + "?tab=splits" : "/datasets"),
              ),
            }),
      );
    } else if (step === 1) {
      if (!loaded) {
        next.disabled = true;
        replace(form, skeleton({ rows: 4 }));
        apiClient
          .systems()
          .then((response) => {
            loaded = true;
            systems = (response.items || []).map((system) => ({
              system,
              selected: false,
              topK: integer(system.default_params?.top_k ?? 5, 1, 1000),
            }));
            if (!signal.aborted) {
              drawStep();
              watch?.tick();
            }
          })
          .catch((error) => {
            replace(form, failure(error, "无法读取记忆项目。"));
          });
        return;
      }

      replace(
        form,
        h("p", { class: "muted" }, "可以先选择项目、调整 Top K。完整测试通过后才能启动评测。"),
        h("div", { class: "row-tight" }, verify, hint, watch?.note),
        ...systems.map(({ system, selected, topK }, index) => {
          const checkbox = h("input", {
            type: "checkbox",
            checked: selected,
          });
          const item = systems[index];
          checkbox.addEventListener("change", () => {
            item.selected = checkbox.checked;
            drawStep();
          });
          const summary = h("summary", {}, "调整 Top K · 当前 " + topK.value);
          topK.oninput = () => {
            summary.textContent = "调整 Top K · 当前 " + topK.value;
            if (watch) {
              system.health = { changed: true, ready: false };
              syncStatuses();
              watch.change();
            }
          };
          item.label = h("span", {});
          const settings = h(
            "details",
            { class: "xp-overrides" },
            summary,
            field("检索 Top K", topK, "控制召回记忆条数。"),
          );
          return h(
            "article",
            { class: ["xp-system-card", selected ? "is-selected" : ""] },
            h(
              "label",
              { class: "xp-pick" },
              checkbox,
              h("span", { class: "xp-system-mark" }, system.name.slice(0, 1)),
              h(
                "span",
                {},
                h("strong", {}, system.name),
                profileSummary(system) ? h("small", { class: "dim" }, profileSummary(system)) : null,
                h(
                  "small",
                  { class: "mono dim" },
                  system.version + " · " + (system.adapter_type === "http_custom" ? "HTTP" : "本地适配器"),
                ),
              ),
              item.label,
            ),
            settings,
          );
        }),
        !systems.length
          ? emptyState({
              title: "还没有接入项目",
              hint: "请先接入记忆项目。",
              action: link("接入记忆项目", target(ctx, "/systems")),
            })
          : null,
      );
      syncStatuses();
    } else {
      const modelFields =
        judge.value === "model" ? field("Judge 模型", judgeModel, "模型名由当前本地推理服务解释。") : null;
      judge.onchange = () => drawStep();
      seedInput.value = split?.seed ?? "全量";
      replace(
        form,
        h(
          "div",
          { class: "xp-dimension" },
          h("span", { class: "xp-kicker" }, "锁定比较维度"),
          h("strong", {}, current?.name || "数据集"),
          h("span", {}, "/"),
          h("strong", {}, split?.name || "切片"),
          h("span", { class: "dim" }, (split?.count || 0) + " 条"),
        ),
        !preview && !canJob() ? h("p", { class: "xp-warn" }, "当前未开启评测任务，暂不能启动。") : null,
        field("实验名称", experimentName, "用于区分后续的实验记录。"),
        field("评测指标", judge, "标注题优先核对证据与答案，其他题按所选指标评测。"),
        field(
          "统一回答模型",
          answerModel,
          canModel()
            ? "留空以首条召回内容作预测。有证据标签的题和选座题优先用规则判分。"
            : "需要开启模型能力。",
        ),
        modelFields,
        field("并发数", concurrency, "同一切片上所有项目使用同一并发数。"),
        field("Seed", seedInput, "抽样 Seed 已随切片冻结，保证项目间题目一致。"),
      );
      form.prepend(hint);
      syncStatuses();
    }
  }

  async function advance() {
    next.disabled = true;
    back.disabled = true;
    try {
      if (step === 0) {
        if (!current || !split) throw Error("请先选择一个数据集切片。");
        if (split.count == null) throw Error("请先把全量切片冻结为有固定条数的切片，再做项目对比。");
        step = 1;
        drawStep();
      } else if (step === 1) {
        const chosen = chosenItems();
        if (!chosen.length) throw Error("请选择至少一个记忆项目。");
        if (chosen.some((item) => !item.topK.checkValidity())) throw Error("请检查检索 Top K。");
        step = 2;
        drawStep();
      } else {
        if (!concurrency.reportValidity()) return;
        if (answerModel.value.trim() && !canModel() && !preview) throw Error("回答模型需要开启模型能力。");
        if (judge.value === "model" && (!canModel() || !judgeModel.value.trim()))
          throw Error("模型裁判需要开启模型能力并填写 Judge 模型。");
        const config = {};
        if (judge.value === "exact_match") config.judge = "exact_match";
        if (judge.value === "model") {
          config.judge_model = judgeModel.value.trim();
          config.metrics = ["f1", "llm_judge"];
        }
        if (answerModel.value.trim()) config.answer_model = answerModel.value.trim();
        const selected = chosenItems();
        if (!selected.length || !selected.every(valid)) throw Error("请先验证所有所选项目。");
        if (preview) {
          const state = readDemoState();
          const id = "preview-" + Date.now().toString(36);
          const experiment = {
            id,
            name: experimentName.value.trim() || current.name + " / " + split.name,
            dataset_id: current.id,
            dataset_name: current.name,
            split_name: split.name,
            status: "running",
            created_at: new Date().toISOString(),
            evaluator_config: config,
            demo: true,
            runs: selected.map(({ system, topK }) => ({
              id: id + "-" + system.id,
              system_id: system.id,
              system_snapshot: {
                ...system,
                default_params: {
                  ...system.default_params,
                  top_k: Number(topK.value),
                  concurrency: Number(concurrency.value),
                },
              },
              status: "running",
              progress: { total: split.count, completed: 0, failed: 0 },
            })),
          };
          state.experiments.unshift(experiment);
          writeDemoState(state);
          closeDialog();
          ctx.navigate("/runs/" + encodeId(id) + "?preview=1");
        } else {
          const overrides = Object.fromEntries(
            selected.map(({ system, topK }) => [
              system.id,
              {
                top_k: Number(topK.value),
                concurrency: Number(concurrency.value),
                ingest_wait_ms: system.default_params?.ingest_wait_ms ?? 0,
              },
            ]),
          );
          const experiment = await apiClient.launch({
            check_ids: Object.fromEntries(selected.map(({ system }) => [system.id, system.health.last.id])),
            name: experimentName.value.trim() || current.name + " / " + split.name,
            dataset_id: current.id,
            split_name: split.name,
            system_ids: selected.map(({ system }) => system.id),
            overrides,
            evaluator_config: config,
          });
          if (!signal.aborted) {
            closeDialog();
            ctx.navigate("/runs/" + encodeId(experiment.id));
          }
        }
      }
    } catch (error) {
      replace(notice, failure(error, "请检查评测配置后重试。"));
    } finally {
      back.disabled = false;
      if (step === 0) next.disabled = !split;
      else syncStatuses();
    }
  }
}
