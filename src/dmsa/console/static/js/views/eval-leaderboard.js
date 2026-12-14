// 代理指标榜单视图：指标与评测类型选择、排名表、横向柱图与未排名清单。
// 契约：榜单只来自 GET /api/eval/leaderboard?metric=&evaluation_type=；
// 缺少所选指标的运行全部落在 unranked，绝不静默丢弃；未知指标由服务端返回 400。

import { h, replace } from "../dom.js";
import { api, abortScope } from "../api.js";
import { num, metricLabel, truncate } from "../format.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { barChart } from "../charts/bar.js";
import { evalHead, errorAlert, metricText, refreshButton } from "./eval-shared.js";
import { exportActions } from "./eval-export.js";
import { boardExport, directionText, rankedColumns, unrankedColumns } from "./eval-leaderboard-parts.js";
import { syncQuery } from "./training-shared.js";

export const meta = { title: "指标榜单", group: "评测", description: "按本地代理指标排序的运行排名" };

const MAX_BARS = 12;

const first = (value) => (Array.isArray(value) ? value[0] : value) || "";

export async function render(ctx) {
  const scope = abortScope();
  const state = {
    metric: first(ctx.query.metric),
    evaluationType: first(ctx.query.evaluation_type),
    board: null,
    notice: "",
  };

  const root = h("div", { class: "stack" });
  const head = h("div", {});
  const controls = h("div", {});
  const body = h("div", { class: "stack" });
  root.append(head, controls, body);
  replace(body, skeleton({ rows: 6, height: 22 }));

  const drawHead = () => {
    replace(
      head,
      evalHead({
        title: "指标榜单",
        lede: "榜单只对本地代理指标排序；控制台不展示、也不暗示任何官方成绩。",
        payload: state.board,
        actions: [h("a", { class: "btn", href: "#/eval/runs" }, "返回列表"), refreshButton(() => load())],
      }),
    );
  };

  const drawControls = () => {
    const board = state.board || {};
    const metrics = board.metrics || [];
    const types = board.evaluation_types || [];
    const current = board.metric || state.metric;
    const metricSelect = h(
      "select",
      {
        class: "select",
        id: "board-metric",
        onchange: (event) => {
          state.metric = event.target.value;
          load();
        },
      },
      metrics.length
        ? metrics.map((item) =>
            h(
              "option",
              { value: item.key, selected: item.key === current },
              `${metricLabel(item.key)} · ${num(item.count)} 个运行 · ${directionText(item.higher_is_better)}`,
            ),
          )
        : h("option", { value: "" }, "没有可用指标"),
    );
    const typeSelect = h(
      "select",
      {
        class: "select",
        id: "board-type",
        onchange: (event) => {
          state.evaluationType = event.target.value;
          load();
        },
      },
      h("option", { value: "" }, "全部评测类型"),
      types.map((item) => h("option", { value: item, selected: item === state.evaluationType }, item)),
    );
    const exported = boardExport(state.board, state.evaluationType);
    replace(
      controls,
      panel({
        span: 12,
        title: "指标与范围",
        subtitle: "指标候选与覆盖数来自服务端；切换后按 metric / evaluation_type 重新取榜单",
        actions: state.board
          ? exportActions({
              base: "dmsa-eval-leaderboard",
              suffix: state.board.metric || state.metric,
              count: exported.count,
              csv: exported.csv,
              markdown: exported.markdown,
            })
          : null,
        body: h(
          "div",
          { class: "toolbar" },
          h("div", { class: "field" }, h("label", { class: "field-label", for: "board-metric" }, "指标"), metricSelect),
          h("div", { class: "field" }, h("label", { class: "field-label", for: "board-type" }, "评测类型"), typeSelect),
          h("button", { class: "btn", onclick: () => load() }, "刷新榜单"),
        ),
      }),
    );
  };

  const draw = () => {
    const board = state.board || {};
    const rows = board.rows || [];
    const unranked = board.unranked || [];
    const metric = board.metric || state.metric;
    const higher = Boolean(board.higher_is_better);
    const ranked = Number.isFinite(Number(board.ranked)) ? Number(board.ranked) : rows.length;
    const total = Number.isFinite(Number(board.total)) ? Number(board.total) : rows.length + unranked.length;
    const direction = directionText(higher);

    replace(
      body,
      state.notice ? h("div", { class: "alert alert-warn" }, h("div", {}, state.notice)) : null,
      panel({
        span: 12,
        title: `${metricLabel(metric)} 榜单`,
        subtitle: `排名按该指标排序；方向：${direction}`,
        actions: badge(direction, { kind: higher ? "ok" : "warn", dot: false }),
        flush: true,
        body: dataTable({
          dense: true,
          maxHeight: 520,
          rowKey: (row) => row.run_id,
          onRowClick: (row) => ctx.navigate(`/eval/runs/${encodeURIComponent(row.run_id)}`),
          columns: rankedColumns(metric),
          rows,
          empty: emptyState({ title: "该指标没有可排名的运行", hint: "换一个指标，或先运行评测。" }),
        }),
        foot: h("span", { class: "muted" }, `已排名 ${num(ranked)} / 共 ${num(total)} 个运行 · 口径：本地代理指标`),
      }),
      panel({
        span: 12,
        title: "前列运行",
        subtitle: `按 ${metricLabel(metric)} 排序的前 ${MAX_BARS} 名`,
        body: rows.length
          ? barChart({
              data: rows.slice(0, MAX_BARS).map((row) => ({ label: truncate(row.run_id, 22), value: Number(row.value) })),
              height: 260,
              horizontal: true,
              format: (value) => metricText(metric, value),
              maxBars: MAX_BARS,
            })
          : emptyState({ title: "暂无数据", hint: "没有可绘制的运行。" }),
      }),
      panel({
        span: 12,
        title: "未参与该指标排序",
        subtitle: `这些运行缺少 ${metricLabel(metric)}，仍计入总数但没有名次`,
        flush: true,
        body: dataTable({
          dense: true,
          maxHeight: 360,
          rowKey: (row) => row.run_id,
          onRowClick: (row) => ctx.navigate(`/eval/runs/${encodeURIComponent(row.run_id)}`),
          columns: unrankedColumns(),
          rows: unranked,
          empty: emptyState({ title: "所有运行都参与了排序", hint: "当前指标与评测类型下没有缺指标的运行。" }),
        }),
        foot: h("span", { class: "muted" }, `未排名 ${num(unranked.length)} 个运行`),
      }),
    );
  };

  async function load(retried = false) {
    replace(body, skeleton({ rows: 6, height: 22 }));
    try {
      state.board = await api.get("/api/eval/leaderboard", {
        query: { metric: state.metric, evaluation_type: state.evaluationType },
        signal: scope.signal,
      });
      state.metric = state.board.metric || state.metric;
      state.notice = "";
      syncQuery(ctx.path, { metric: state.metric, evaluation_type: state.evaluationType });
      drawHead();
      drawControls();
      draw();
    } catch (error) {
      if (state.metric && !state.board && !retried) {
        // 深链给出的指标被服务端拒绝（400）：回退到服务端默认指标，并把原因留在界面上。
        const rejected = state.metric;
        state.metric = "";
        await load(true);
        if (state.board) {
          state.notice = `指标 ${rejected} 不存在（服务端返回 400），已回退到 ${state.board.metric || "默认指标"}。`;
          draw();
        }
        return;
      }
      drawHead();
      drawControls();
      replace(body, errorAlert(error));
    }
  }

  await load();
  return root;
}
