// 概览视图：库级 KPI、写入时间线、向量覆盖、可选表覆盖与能力开关。

import { h, replace, clear } from "../dom.js";
import { api, abortScope } from "../api.js";
import { num, percent, relative, truncate } from "../format.js";
import { panel, stat, kv } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { tabs } from "../components/tabs.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { meter } from "../components/meter.js";
import { barChart } from "../charts/bar.js";
import { timelineChart } from "../charts/timeline.js";
import { icon } from "../icons.js";

export const meta = { title: "概览", group: "记忆", description: "库级计数、时间线与向量覆盖" };

const TABLE_LABELS = {
  procedures: "流程卡",
  procedure_terms: "流程词项",
  write_conflicts: "写冲突",
  memory_consolidations: "合并记录",
  memory_transfers: "迁移记录",
  memory_lineage: "血缘边",
  temporal_facts: "时序事实",
  episode_versions: "情节版本",
  evidence_fields: "证据字段",
  memory_stats: "使用统计",
  media_assets: "媒体资产",
  test_contracts: "测试契约",
  code_anchors: "代码锚点",
  code_relations: "代码关系",
  exact_terms: "精确词项",
  repo_snapshots: "仓库快照",
  rsi_traces: "检索轨迹",
  rsi_feedback: "反馈标注",
  rsi_events: "进化事件",
  rsi_versions: "策略版本",
  rsi_active: "生效策略",
  rsi_task_results: "任务结果",
};

const BUCKETS = [
  { id: "day", label: "按天" },
  { id: "week", label: "按周" },
  { id: "month", label: "按月" },
];

function kpiCard(label, value, hint, extra) {
  return panel({
    span: 3,
    className: "is-interactive",
    body: stat({ label, value, hint, spark: extra }),
  });
}

function distributionPanel(title, subtitle, counts, span = 4) {
  const data = (counts || []).map((item) => ({ label: item.name, value: item.count }));
  return panel({
    span,
    title,
    subtitle,
    body: data.length
      ? barChart({ data, height: 180, format: (v) => num(v) })
      : emptyState({ title: "暂无数据", hint: "写入记忆后这里会出现分布。" }),
  });
}

function coveragePanel(overview) {
  const coverage = overview.vector_coverage || {};
  const ratio = Number(coverage.ratio || 0);
  const models = overview.vector_models || [];
  const missing = coverage.scopes_without_vectors || [];
  return panel({
    span: 4,
    title: "向量覆盖",
    subtitle: "SQLite 是唯一事实源；向量是可重建的派生索引",
    body: [
      meter(ratio, { kind: ratio > 0.95 ? "ok" : ratio > 0.5 ? "warn" : "bad", showValue: true }),
      h("div", { class: "muted" }, `${num(coverage.vectors)} / ${num(coverage.chunks)} 条切片已有向量`),
      models.length
        ? h(
            "div",
            { class: "tag-list" },
            models.map((model) =>
              h("span", { class: "chip", title: `${model.dimension} 维` }, `${truncate(model.name, 22)} · ${model.dimension}d · ${num(model.count)}`),
            ),
          )
        : h("div", { class: "muted" }, "尚未建立任何向量指纹"),
      missing.length
        ? h(
            "div",
            { class: "stack" },
            h("div", { class: "chart-title" }, "缺口 scope"),
            h(
              "div",
              { class: "tag-list" },
              missing.slice(0, 8).map((item) => h("span", { class: "chip" }, `${item.scope} · ${num(item.chunks)}`)),
            ),
          )
        : null,
    ],
    foot: h("a", { class: "link", href: "#/governance" }, "前往治理与运维 →"),
  });
}

function tablesPanel(overview) {
  const tables = overview.tables || {};
  const rows = Object.entries(tables)
    .map(([name, count]) => ({ name, label: TABLE_LABELS[name] || name, count }))
    .sort((a, b) => b.count - a.count);
  return panel({
    span: 6,
    title: "可选表覆盖",
    subtitle: "表不存在说明该能力尚未被使用，不代表库损坏",
    flush: true,
    body: dataTable({
      dense: true,
      maxHeight: 320,
      columns: [
        { key: "label", label: "能力", render: (row) => row.label },
        { key: "name", label: "表名", render: (row) => h("span", { class: "cell-id" }, row.name) },
        { key: "count", label: "行数", align: "right", render: (row) => num(row.count) },
      ],
      rows,
      empty: emptyState({ title: "没有任何可选表", hint: "旧库或空库会出现这种情况。" }),
    }),
  });
}

function corpusPanel(overview) {
  const corpus = overview.corpus || {};
  const conflicts = overview.conflicts || {};
  return panel({
    span: 6,
    title: "语料与冲突",
    subtitle: "语料身份用于跨库比较；冲突需要人工裁决",
    body: [
      kv([
        ["语料指纹", h("span", { class: "mono" }, corpus.corpus_id_prefix || "—")],
        ["语料代数", corpus.corpus_generation || "0"],
        ["带 revision 的 scope", num(corpus.scopes_with_revision)],
        ["后端", overview.backend || "—"],
        ["最近修改", relative(overview.modified_at)],
      ]),
      h(
        "div",
        { class: "row-tight" },
        Object.keys(conflicts).length
          ? Object.entries(conflicts).map(([status, count]) =>
              badge(`${status} · ${num(count)}`, { kind: status === "open" ? "warn" : "neutral" }),
            )
          : badge("无写冲突", { kind: "ok" }),
      ),
    ],
    foot: h("a", { class: "link", href: "#/governance" }, "查看冲突与信任报告 →"),
  });
}

function shortcutsPanel() {
  const items = [
    { href: "#/memories", icon: "memories", title: "记忆浏览", hint: "筛选、导出与切片详情" },
    { href: "#/search", icon: "search", title: "检索实验室", hint: "sparse / hybrid / as-of / 解释" },
    { href: "#/graph", icon: "graph", title: "记忆图谱", hint: "代码锚点、关系与血缘" },
    { href: "#/eval/runs", icon: "runs", title: "评测运行", hint: "产物、对比与指标榜单" },
    { href: "#/datasets", icon: "datasets", title: "数据集注册表", hint: "本地基准与清单构建" },
    { href: "#/training", icon: "policy", title: "策略进化", hint: "RSI 版本、回放门禁与标注" },
  ];
  return panel({
    span: 12,
    title: "下一步",
    subtitle: "控制台四大板块的入口",
    body: h(
      "div",
      { class: "grid-auto" },
      items.map((item) =>
        h(
          "a",
          { class: "stage", href: item.href, style: "text-decoration:none;color:inherit" },
          h("div", { class: "row-tight" }, icon(item.icon, { size: 16 }), h("span", { class: "stage-name" }, item.title)),
          h("div", { class: "stage-meta" }, item.hint),
        ),
      ),
    ),
  });
}

export async function render(ctx) {
  const scope = abortScope();
  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const bento = h("div", { class: "bento" });
  root.append(head, bento);
  replace(bento, skeleton({ rows: 6, height: 96 }));

  const [overview, facets] = await Promise.all([
    api.get("/api/overview", { signal: scope.signal }),
    api.get("/api/facets", { signal: scope.signal }),
  ]);

  replace(
    head,
    h(
      "div",
      {},
      h("h1", {}, "记忆库概览"),
      h("p", { class: "lede" }, "SQLite 是唯一事实源；向量索引、图谱与评测产物都是可重建的派生视图。"),
    ),
    h(
      "div",
      { class: "actions" },
      h("button", { class: "btn", onclick: () => ctx.refresh() }, icon("refresh", { size: 15 }), "刷新"),
      h("a", { class: "btn btn-primary", href: "#/memories" }, "浏览记忆"),
    ),
  );

  const counts = overview.counts || {};
  clear(bento);
  bento.append(
    kpiCard("切片", num(counts.chunks), `${num(counts.messages)} 条来源消息`),
    kpiCard("请求", num(counts.requests), `${num(counts.scopes)} 个 scope`),
    kpiCard("向量", num(counts.vectors), `覆盖率 ${percent(overview.vector_coverage?.ratio || 0)}`),
    kpiCard("可选表", num(Object.keys(overview.tables || {}).length), "已启用能力数"),
  );

  const timelineBody = h("div", { class: "stack" });
  const drawTimeline = async (bucket) => {
    replace(timelineBody, skeleton({ rows: 3, height: 24 }));
    const data = await api.get("/api/timeline", { query: { bucket }, signal: scope.signal });
    replace(
      timelineBody,
      data.points?.length
        ? timelineChart({ points: data.points.map((p) => ({ t: p.bucket, value: p.chunks })), height: 220, format: (v) => num(v) })
        : emptyState({ title: "暂无时间线", hint: "写入带时间戳的消息后这里会出现趋势。" }),
    );
  };

  bento.append(
    panel({
      span: 8,
      title: "写入时间线",
      subtitle: "按切片数聚合；来源消息时间戳缺失的记录不参与",
      actions: tabs({ items: BUCKETS, active: "day", onChange: (id) => drawTimeline(id) }),
      body: timelineBody,
    }),
    coveragePanel(overview),
    distributionPanel("角色分布", "来源消息角色", facets.role_counts),
    distributionPanel("结果分布", "请求结果标签", facets.outcome_counts),
    panel({
      span: 4,
      title: "scope 分布",
      subtitle: `${num((facets.scope_counts || []).length)} 个`,
      body: (facets.scope_counts || []).length
        ? h(
            "div",
            { class: "tag-list scroll-y max-h-360" },
            facets.scope_counts.map((item) => h("span", { class: "chip" }, `${item.name} · ${num(item.count)}`)),
          )
        : emptyState({ title: "没有 scope", hint: "空库。" }),
    }),
    tablesPanel(overview),
    corpusPanel(overview),
    shortcutsPanel(),
  );

  await drawTimeline("day");
  return root;
}
