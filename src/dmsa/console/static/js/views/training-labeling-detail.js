// 标注工作台：轨迹证据详情与显式标签表单。
// 契约：相关证据复选框永远不预填（relevant_ids 只能由人工逐条勾选）；已确认证据只读展示。

import { h } from "../dom.js";
import { num, datetime, relative, truncate, shortId } from "../format.js";
import { kv, sectionTitle } from "../components/panel.js";
import { badge } from "../components/badge.js";
import { jsonView } from "../components/json.js";
import { icon } from "../icons.js";
import { canWrite } from "../store.js";
import { FEEDBACK_KINDS, OUTCOMES, kindLabel, outcomeLabel, warnAlert } from "./training-shared.js";

/** 未选中轨迹时的右侧空态。 */
export const PICK_HINT = { title: "选择一条轨迹", hint: "点击左侧任意行查看命中证据并写入标签。" };

const evidenceRow = (item) =>
  h(
    "label",
    { class: "check" },
    h("input", { type: "checkbox", dataset: { evidence: item.id } }),
    h("span", { class: "cell-id" }, item.id),
    badge(item.role || "—", { kind: "neutral", dot: false }),
    h("span", { class: "truncate", style: "max-width:360px;display:inline-block", title: item.preview || "" }, truncate(item.preview, 110)),
  );

const labelForm = ({ resultBox, onSubmit }) =>
  h(
    "div",
    { class: "stack" },
    warnAlert("禁止自动标注", "相关证据必须由人工逐条确认。用命中列表或任务成败自动补全 relevant_ids 会伪造回放门禁的标签，让策略进化失去意义。"),
    h(
      "div",
      { class: "form-grid" },
      h(
        "div",
        { class: "field" },
        h("label", { class: "field-label", for: "label-outcome" }, "任务结果"),
        h("select", { class: "select", id: "label-outcome" }, h("option", { value: "" }, "请选择…"), OUTCOMES.map((item) => h("option", { value: item.id }, item.label))),
      ),
      h(
        "div",
        { class: "field" },
        h("label", { class: "field-label", for: "label-kind" }, "失败类型"),
        h("select", { class: "select", id: "label-kind" }, h("option", { value: "" }, "请选择…"), FEEDBACK_KINDS.map((item) => h("option", { value: item.id }, `${item.label}（${item.id}）`))),
      ),
      h(
        "div",
        { class: "field" },
        h("label", { class: "field-label", for: "labeled-by" }, "标注人"),
        h("input", { class: "input", id: "labeled-by", placeholder: "例如 annotator-7" }),
      ),
    ),
    canWrite()
      ? h(
          "div",
          { class: "row" },
          h("button", { class: "btn btn-primary", onclick: onSubmit }, icon("check", { size: 15 }), "写入标签"),
          h("span", { class: "muted" }, "同一轨迹只能有一份标签：重复提交相同标签不会新增记录。"),
        )
      : warnAlert("未开启写操作", "需要 --allow-writes 才能写入标签；当前只能查看轨迹与命中证据。"),
    resultBox,
  );

/**
 * 构造右侧详情节点（供 replace(detailBody, ...) 使用）。
 * @param {{detail: any, resultBox: HTMLElement, onSubmit: () => void}} options
 * @returns {Array<HTMLElement|null>}
 */
export function detailNodes({ detail, resultBox, onSubmit }) {
  const evidence = detail.evidence || [];
  const existing = detail.relevant_ids || [];
  return [
    kv([
      ["轨迹 ID", h("span", { class: "mono" }, detail.trace_id)],
      ["查询", detail.query],
      ["top_k / 命中", `${num(detail.top_k)} / ${num((detail.hits || []).length)}`],
      ["仓库 / 任务", `${detail.repo || "—"} / ${detail.task_id || "—"}`],
      ["策略 / 语料", `${shortId(detail.policy, 12) || "—"} / ${shortId(detail.corpus_hash, 12) || "—"}`],
      ["时间", `${datetime(detail.created_at)}（${relative(detail.created_at)}）`],
      ["已有标签", detail.labeled ? `${outcomeLabel(detail.outcome)} · ${kindLabel(detail.kind)}` : "未标注"],
    ]),
    (detail.task_result || []).length
      ? h("div", { class: "stack" }, sectionTitle("任务结果"), kv(detail.task_result.map((item) => [item.task_id, `${item.outcome} · token ${num(item.tokens)}`])))
      : null,
    existing.length
      ? h("div", { class: "stack" }, sectionTitle("已确认证据（只读）"), h("div", { class: "tag-list" }, existing.map((id) => h("span", { class: "chip mono" }, id))))
      : null,
    sectionTitle("命中证据", { hint: "逐条勾选真正相关的证据 ID" }),
    evidence.length
      ? h("div", { class: "stack scroll-y max-h-360" }, evidence.map(evidenceRow))
      : warnAlert("没有可预览的命中证据", "chunks 表缺失或该轨迹没有命中，无法在此勾选相关证据。"),
    labelForm({ resultBox, onSubmit }),
  ];
}

/** 最近一次写入结果节点。 */
export function resultNodes(result) {
  return [sectionTitle("最近一次写入结果"), jsonView(result, { maxHeight: 240 })];
}
