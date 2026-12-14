// 评测运行详情视图：元数据、评测流程、指标卡、arm×噪声热力图、分类柱图与逐任务行。

import { h, replace, clear } from "../dom.js";
import { api, abortScope } from "../api.js";
import { num, bytes, duration, datetime, relative, metricLabel, metricValue, shortId } from "../format.js";
import { panel, stat, kv } from "../components/panel.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { jsonView } from "../components/json.js";
import { meter } from "../components/meter.js";
import { heatmap } from "../charts/heatmap.js";
import { barChart } from "../charts/bar.js";
import {
  evalHead,
  errorAlert,
  higherIsBetter,
  isNumber,
  isRatio,
  kindBadge,
  matrixMetrics,
  metricText,
  refreshButton,
} from "./eval-shared.js";
import { rowsPanel } from "./eval-detail-rows.js";
import { exportActions } from "./eval-export.js";
import { detailExport } from "./eval-detail-export.js";

export const meta = { title: "运行详情", group: "评测", description: "评测流程、指标矩阵与逐任务行" };

function stageNode(index, name, metaText, state) {
  return h(
    "div",
    { class: ["stage", state ? `is-${state}` : ""] },
    h("div", { class: "stage-index" }, `阶段 ${index}`),
    h("div", { class: "stage-name" }, name),
    h("div", { class: "stage-meta" }, metaText),
  );
}

function meterKind(key, value) {
  const n = Number(value);
  const good = higherIsBetter(key) ? n : 1 - n;
  return good > 0.6 ? "ok" : good > 0.3 ? "warn" : "bad";
}

export async function render(ctx) {
  const scope = abortScope();
  const runId = ctx.params.runId || "";
  const root = h("div", { class: "stack" });
  const head = h("div", {});
  const bento = h("div", { class: "bento" });
  root.append(head, bento);
  replace(bento, skeleton({ rows: 6, height: 96 }));

  let detail;
  try {
    detail = await api.get(`/api/eval/runs/${encodeURIComponent(runId)}`, { signal: scope.signal });
  } catch (error) {
    replace(
      head,
      evalHead({
        title: `运行 ${runId}`,
        lede: "无法读取该产物。",
        payload: null,
        actions: [h("a", { class: "btn", href: "#/eval/runs" }, "返回列表"), refreshButton(() => ctx.refresh())],
      }),
    );
    replace(bento, errorAlert(error));
    return root;
  }

  const summary = detail.summary || {};
  const metadata = summary.run_metadata || {};
  const headline = summary.headline || {};
  const matrix = detail.metrics_by_arm_and_noise || {};
  const byKind = detail.metrics_by_task_kind || {};
  const degradation = detail.noise_degradation_low_to_high || {};
  const noiseLevels = detail.noise_levels || {};
  const metricsDetail = detail.metrics_detail || {};
  const metrics = matrixMetrics(matrix);
  const activeMetric = { current: metrics.includes("evidence_recall") ? "evidence_recall" : metrics[0] || "" };

  const exportBar = () => {
    const exported = detailExport({
      runId,
      detail,
      summary,
      metadata,
      headline,
      matrix,
      metric: activeMetric.current,
    });
    return exportActions({
      base: "dmsa-eval-run",
      suffix: runId,
      count: exported.count,
      csv: exported.csv,
      markdown: exported.markdown,
    });
  };

  replace(
    head,
    evalHead({
      title: `运行 ${runId}`,
      lede: "产物只包含本地代理指标；逐任务行按需分页读取，不随详情内联。",
      payload: detail,
      actions: [
        h("a", { class: "btn", href: "#/eval/runs" }, "返回列表"),
        h("a", { class: "btn", href: "#/eval/leaderboard" }, "指标榜单"),
        exportBar(),
        refreshButton(() => ctx.refresh()),
      ],
    }),
  );

  const rowCount = Number(summary.row_count || 0);
  const arms = Array.isArray(metadata.arms) ? metadata.arms : Object.keys(matrix);
  const noiseCount = Object.keys(noiseLevels).length;
  const headlineCount = Object.keys(headline).length;
  const hasMetrics = Object.keys(metricsDetail).length > 0;

  const metaPanel = panel({
    span: 6,
    title: "运行元数据",
    subtitle: summary.file || "",
    actions: kindBadge(summary.kind),
    body: kv([
      ["数据集 / 清单", metadata.dataset || metadata.manifest || "—"],
      ["种子", metadata.seed ?? "—"],
      ["git commit", h("span", { class: "mono", title: metadata.git_commit || "" }, shortId(metadata.git_commit, 12) || "—")],
      ["arms", arms.join(" · ") || "—"],
      ["任务行数", num(rowCount)],
      [
        "噪声档行数",
        noiseCount
          ? h(
              "div",
              { class: "tag-list" },
              Object.entries(noiseLevels).map(([level, count]) => h("span", { class: "chip" }, `${level} · ${num(count)}`)),
            )
          : "—",
      ],
      ["墙钟耗时", isNumber(metadata.wall_seconds) ? duration(Number(metadata.wall_seconds) * 1000) : "—"],
      ["schema / 评测类型", `${summary.schema_version ?? "—"} · ${detail.evaluation_type || "unknown"}`],
      ["修改时间", `${datetime(summary.modified_at)}（${relative(summary.modified_at)}）`],
      ["体积", bytes(summary.size_bytes)],
    ]),
  });

  const pipelinePanel = panel({
    span: 6,
    title: "评测流程",
    subtitle: "按产物形状还原 Ingest → Search → Evaluate 三段",
    body: h("div", { class: "pipeline" }, [
      stageNode(1, "Ingest 写入", rowCount > 0 ? `${num(rowCount)} 条任务行` : "产物不含逐任务行", rowCount > 0 ? "done" : ""),
      stageNode(
        2,
        "Search 检索",
        arms.length ? `arms ${arms.length} 个 · 噪声档 ${noiseCount} 个` : "产物不含检索矩阵",
        arms.length ? "done" : "",
      ),
      stageNode(
        3,
        "Evaluate 聚合",
        headlineCount ? `${headlineCount} 个关键指标` : hasMetrics ? "缺少可比较的关键指标" : "产物没有指标",
        headlineCount ? "done" : hasMetrics ? "active" : "failed",
      ),
    ]),
  });

  const metricCards = Object.entries(headline).map(([key, value]) =>
    panel({
      span: 3,
      className: "is-interactive",
      body: [
        stat({ label: metricLabel(key), value: metricText(key, value), hint: key }),
        isRatio(key, value) ? meter(Number(value), { kind: meterKind(key, value), showValue: false }) : null,
      ],
    }),
  );

  const matrixBody = h("div", { class: "stack" });
  const kindBody = h("div", { class: "stack" });

  const drawSlices = () => {
    const metric = activeMetric.current;
    const rows = Object.keys(matrix);
    const cols = Array.from(new Set(rows.flatMap((arm) => Object.keys(matrix[arm] || {}))));
    const values = rows.map((arm) =>
      cols.map((col) => {
        const value = matrix[arm]?.[col]?.[metric];
        return isNumber(value) ? Number(value) : null;
      }),
    );
    replace(
      matrixBody,
      rows.length && cols.length
        ? heatmap({
            rows,
            cols,
            values,
            format: (value) => (value === null || value === undefined ? "—" : metricText(metric, value)),
          })
        : emptyState({ title: "没有 arm × 噪声矩阵", hint: "该产物未提供 metrics_by_arm_and_noise。" }),
    );
    const kindData = Object.entries(byKind)
      .map(([kind, cell]) => ({ label: kind, value: isNumber(cell?.[metric]) ? Number(cell[metric]) : null }))
      .filter((item) => item.value !== null);
    replace(
      kindBody,
      kindData.length
        ? barChart({ data: kindData, height: 200, format: (value) => metricText(metric, value) })
        : emptyState({ title: "没有任务类型切片", hint: "该产物未提供 metrics_by_task_kind。" }),
    );
  };

  const metricSelect = metrics.length
    ? h(
        "select",
        {
          class: "select",
          style: "max-width:240px",
          onchange: (event) => {
            activeMetric.current = event.target.value;
            drawSlices();
          },
        },
        metrics.map((metric) =>
          h("option", { value: metric, selected: metric === activeMetric.current }, metricLabel(metric)),
        ),
      )
    : null;

  const degradationData = Object.entries(degradation)
    .map(([arm, value]) => ({ label: arm, value: isNumber(value) ? Number(value) : null }))
    .filter((item) => item.value !== null);

  const byQuestionType = metricsDetail.by_question_type;

  clear(bento);
  bento.append(
    metaPanel,
    pipelinePanel,
    ...metricCards,
    panel({
      span: 12,
      title: "arm × 噪声矩阵",
      subtitle: "每个单元格是该 arm 在该噪声档下的指标值；右上角切换指标",
      actions: metricSelect,
      body: matrixBody,
    }),
    panel({ span: 6, title: "任务类型切片", subtitle: "指标与矩阵保持一致", body: kindBody }),
    panel({
      span: 6,
      title: "噪声退化（低 → 高）",
      subtitle: "落差越大说明该 arm 越受噪声影响",
      body: degradationData.length
        ? barChart({ data: degradationData, height: 200, format: (value) => metricValue(value) })
        : emptyState({ title: "没有退化数据", hint: "该产物未提供 noise_degradation_low_to_high。" }),
    }),
    panel({
      span: 12,
      title: "全部指标",
      subtitle: "metrics_detail 原文，未做任何换算",
      body: jsonView(metricsDetail, { maxHeight: 360 }),
    }),
    rowsPanel({
      runId,
      signal: scope.signal,
      navigate: ctx.navigate,
      armOptions: Array.from(new Set([...arms, ...Object.keys(matrix)])),
      noiseOptions: Object.keys(noiseLevels),
      kindOptions: Object.keys(byKind),
      questionTypes: byQuestionType && typeof byQuestionType === "object" ? Object.keys(byQuestionType) : [],
    }),
  );

  drawSlices();
  return root;
}
