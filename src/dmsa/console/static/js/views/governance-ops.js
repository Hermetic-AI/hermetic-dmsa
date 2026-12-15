// 治理视图的写分区：流程沉淀、合并与迁移历史、运维动作。

import { h, replace, qs } from "../dom.js";
import { api, describeError } from "../api.js";
import { num, datetime, relative, truncate } from "../format.js";
import { sectionTitle } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { badge } from "../components/badge.js";
import { emptyState } from "../components/empty.js";
import { openDrawer, openDialog } from "../components/drawer.js";
import { jsonView } from "../components/json.js";
import { toast } from "../components/toast.js";
import { icon } from "../icons.js";
import { canWrite } from "../store.js";
import { writeGuard, field, textInput, numberInput, listOf, loadSection, confirmAction } from "./governance-shared.js";

/** 流程卡列表与沉淀动作。 */
export async function proceduresSection({ state, signal, writeSignal, body, reload }) {
  await loadSection(body, async () => {
    const data = await api.get("/api/procedures", { query: { scope: state.scope, repo: state.repo, limit: 50 }, signal });
    const rows = data.procedures || [];
    const guard = writeGuard();
    const add = () =>
      confirmAction({
        title: "沉淀流程卡",
        description: "正文必须包含显式有序步骤，否则不会落盘。",
        fields: [
          field("p-request", "request_id", textInput("p-request", "", "幂等键，例如 req-2026-01")),
          field("p-session", "session_id", textInput("p-session", "", "会话 ID")),
          field("p-content", "content", h("textarea", { class: "textarea", id: "p-content", placeholder: "1. 复现现象\n2. 定位根因\n3. 验证修复" })),
        ],
        confirmLabel: "写入",
        path: "/api/procedures",
        validate: () => {
          if (!qs("#p-request")?.value.trim()) return "request_id 不能为空";
          if (!qs("#p-session")?.value.trim()) return "session_id 不能为空";
          return qs("#p-content")?.value.trim() ? "" : "content 不能为空";
        },
        payload: () => ({
          scope: state.scope,
          repo: state.repo,
          request_id: qs("#p-request")?.value.trim() || "",
          session_id: qs("#p-session")?.value.trim() || "",
          content: qs("#p-content")?.value || "",
        }),
        signal: writeSignal,
        success: (result) => (result.stored ? "流程已沉淀" : "正文缺少显式步骤，未落盘"),
        done: reload,
      });
    return h(
      "div",
      { class: "stack" },
      guard ?? h("div", { class: "row" }, h("button", { class: "btn btn-primary", onclick: add }, icon("plus", { size: 15 }), "沉淀流程")),
      dataTable({
        dense: true,
        maxHeight: 480,
        rowKey: (row) => row.id,
        onRowClick: (row) => openDrawer({ title: row.title || "流程卡", subtitle: row.id, body: h("div", { class: "stack" }, sectionTitle("原始记录"), jsonView(row, { maxHeight: 420 })) }),
        columns: [
          { key: "title", label: "标题", render: (row) => truncate(row.title, 60) },
          { key: "steps", label: "步骤", align: "right", render: (row) => num(listOf(row.steps).length) },
          { key: "trigger_terms", label: "触发词项", render: (row) => listOf(row.trigger_terms).slice(0, 6).join("、") || "—" },
          { key: "outcome", label: "结果", render: (row) => row.outcome || "—" },
          { key: "created_at", label: "创建", render: (row) => h("span", { title: datetime(row.created_at) }, relative(row.created_at)) },
        ],
        rows,
        empty: emptyState({ title: "没有流程卡", hint: "沉淀带显式步骤的经验后这里会出现流程。" }),
      }),
    );
  });
}

/** 合并与迁移历史，以及运行合并 / 运行迁移动作。 */
export async function historySection({ state, signal, writeSignal, body, reload }) {
  await loadSection(body, async () => {
    const [consolidated, transferred] = await Promise.all([
      api.get("/api/consolidations", { query: { scope: state.scope, repo: state.repo }, signal }),
      api.get("/api/transfers", { query: { scope: state.scope, repo: state.repo }, signal }),
    ]);
    const guard = writeGuard();
    const runConsolidate = () =>
      confirmAction({
        title: "运行合并",
        description: "把同一作用域里重复出现的经验合并成一条通用规则；只新增派生条目，不删除原始证据。",
        fields: [
          field("c-min-group", "min_group", numberInput("c-min-group", 2, { min: 2, max: 20 })),
          field("c-limit", "limit", numberInput("c-limit", 500, { min: 1, max: 2000 })),
        ],
        confirmLabel: "运行合并",
        path: "/api/consolidate",
        validate: () => (Number(qs("#c-min-group")?.value) >= 2 ? "" : "min_group 至少为 2"),
        payload: () => ({ scope: state.scope, repo: state.repo, min_group: Number(qs("#c-min-group")?.value), limit: Number(qs("#c-limit")?.value) }),
        signal: writeSignal,
        success: (result) => `合并完成：写入 ${num((result.written || []).length)} 条，跳过 ${num((result.skipped || []).length)} 组`,
        done: reload,
      });
    const runTransfer = () =>
      confirmAction({
        title: "运行迁移",
        description: "把不依赖具体路径与符号的通用规则复制到目标仓库子域。",
        fields: [
          field("t-source", "source_repo", textInput("t-source", state.repo, "来源仓库子域")),
          field("t-target", "target_repo", textInput("t-target", "", "目标仓库子域（必填）")),
          field("t-limit", "limit", numberInput("t-limit", 500, { min: 1, max: 2000 })),
        ],
        confirmLabel: "运行迁移",
        path: "/api/transfer",
        validate: () => {
          const target = qs("#t-target")?.value.trim() || "";
          if (!target) return "target_repo 不能为空";
          return target === (qs("#t-source")?.value.trim() || "") ? "source_repo 与 target_repo 必须不同" : "";
        },
        payload: () => ({
          scope: state.scope,
          repo: state.repo,
          source_repo: qs("#t-source")?.value.trim() || "",
          target_repo: qs("#t-target")?.value.trim() || "",
          limit: Number(qs("#t-limit")?.value),
        }),
        signal: writeSignal,
        success: (result) => `迁移完成：迁出 ${num((result.transferred || []).length)} 条，拒绝 ${num((result.skipped || []).length)} 条`,
        done: reload,
      });
    const consolidations = consolidated.consolidations || [];
    const transfers = transferred.transfers || [];
    return h(
      "div",
      { class: "stack" },
      guard ?? h("div", { class: "row" }, h("button", { class: "btn btn-primary", onclick: runConsolidate }, icon("play", { size: 15 }), "运行合并"), h("button", { class: "btn", onclick: runTransfer }, icon("play", { size: 15 }), "运行迁移")),
      sectionTitle("合并记录", { hint: `${num(consolidations.length)} 条` }),
      dataTable({
        dense: true,
        maxHeight: 320,
        rowKey: (row) => row.id,
        onRowClick: (row) => openDrawer({ title: "合并记录", subtitle: row.id, body: jsonView(row, { maxHeight: 420 }) }),
        columns: [
          { key: "rule", label: "规则", render: (row) => h("span", { class: "truncate", style: "max-width:420px;display:inline-block", title: row.rule }, truncate(row.rule, 110)) },
          { key: "source_ids", label: "来源", align: "right", render: (row) => num((row.source_ids || []).length) },
          { key: "transferable", label: "可迁移", render: (row) => (row.transferable ? badge("可迁移", { kind: "ok", dot: false }) : badge("含仓库标识", { kind: "warn", dot: false })) },
          { key: "created_at", label: "创建", render: (row) => h("span", { title: datetime(row.created_at) }, relative(row.created_at)) },
        ],
        rows: consolidations,
        empty: emptyState({ title: "没有合并记录", hint: "运行合并后这里会出现派生规则。" }),
      }),
      sectionTitle("迁移记录", { hint: `${num(transfers.length)} 条` }),
      dataTable({
        dense: true,
        maxHeight: 320,
        rowKey: (row) => row.id,
        onRowClick: (row) => openDrawer({ title: "迁移记录", subtitle: row.id, body: jsonView(row, { maxHeight: 420 }) }),
        columns: [
          { key: "source_scope", label: "来源作用域", render: (row) => h("span", { class: "cell-id" }, row.source_scope) },
          { key: "target_scope", label: "目标作用域", render: (row) => h("span", { class: "cell-id" }, row.target_scope) },
          { key: "source_ids", label: "来源", align: "right", render: (row) => num((row.source_ids || []).length) },
          { key: "created_at", label: "创建", render: (row) => h("span", { title: datetime(row.created_at) }, relative(row.created_at)) },
        ],
        rows: transfers,
        empty: emptyState({ title: "没有迁移记录", hint: "运行迁移后这里会出现跨仓库派生规则。" }),
      }),
    );
  });
}

/** 运维面板：遗忘恢复、向量重建、仓库快照与作用域删除。 */
export async function opsSection({ state, writeSignal, body, reload }) {
  const guard = writeGuard();
  const forget = () =>
    confirmAction({
      title: "遗忘淘汰",
      description: "淘汰长期未使用且信任度低于阈值的条目：被淘汰条目退出证据交付，但记录保留，可随时在下方恢复。",
      fields: [
        field("f-floor", "信任度阈值 floor（0..1）", numberInput("f-floor", 0.1, { min: 0, max: 1 })),
        field("f-age", "最短闲置天数", numberInput("f-age", 30, { min: 0, max: 3650 })),
      ],
      confirmLabel: "执行遗忘",
      path: "/api/governance/forget",
      validate: () => {
        const floor = Number(qs("#f-floor")?.value);
        if (!Number.isFinite(floor) || floor < 0 || floor > 1) return "floor 必须在 0..1 之间";
        return "";
      },
      payload: () => ({
        scope: state.scope,
        repo: state.repo,
        floor: Number(qs("#f-floor")?.value || 0.1),
        min_age_days: Number(qs("#f-age")?.value || 30),
      }),
      signal: writeSignal,
      success: (result) => `遗忘完成：${num(result.count)} 条候选，淘汰 ${num(result.evicted)} 条`,
      done: reload,
    });
  const restoreIds = () =>
    (qs("#f-restore")?.value || "")
      .split(/[\n,，;；\s]+/)
      .map((item) => item.trim())
      .filter(Boolean);
  const restore = () =>
    confirmAction({
      title: "恢复被淘汰条目",
      description: "取消淘汰标记，让条目重新参与检索。切片 ID 可在「记忆浏览 → 详情」里复制。",
      fields: [
        field(
          "f-restore",
          "切片 ID（每行一个，至少一个）",
          h("textarea", { class: "textarea", id: "f-restore", placeholder: "chunk-id-1\nchunk-id-2" }),
        ),
      ],
      confirmLabel: "恢复",
      path: "/api/governance/restore",
      validate: () => (restoreIds().length ? "" : "至少填写一个切片 ID"),
      payload: () => ({ scope: state.scope, repo: state.repo, chunk_ids: restoreIds() }),
      signal: writeSignal,
      success: (result) => `已恢复 ${num(result.restored)} 条`,
      done: reload,
    });
  const reindex = () =>
    confirmAction({
      title: "重建向量索引",
      description: "补齐缺失向量并把已存向量原样重发布到远端索引；幂等，中断后可重跑。",
      fields: [
        field("r-max", "max_chunks", numberInput("r-max", 0, { min: 0, max: 100000, placeholder: "0 表示补到没有缺口" })),
        field("r-embed", "embed_batch", numberInput("r-embed", 64, { min: 1, max: 512 })),
        field("r-publish", "publish_batch", numberInput("r-publish", 256, { min: 1, max: 4096 })),
      ],
      confirmLabel: "开始重建",
      path: "/api/reindex",
      payload: () => ({
        scope: state.scope,
        repo: state.repo,
        max_chunks: Number(qs("#r-max")?.value || 0),
        embed_batch: Number(qs("#r-embed")?.value || 64),
        publish_batch: Number(qs("#r-publish")?.value || 256),
      }),
      signal: writeSignal,
      success: (result) => `重建完成：补算 ${num(result.embedded)}，发布 ${num(result.published)}，仍缺 ${num(result.pending)}${result.aborted ? `（中止于 ${result.aborted}）` : ""}`,
      done: reload,
    });
  const snapshot = () =>
    confirmAction({
      title: "生成仓库快照",
      description: "扫描仓库符号并保存快照；root 必须落在控制台仓库根之内。",
      fields: [field("s-root", "root", textInput("s-root", ".", "相对仓库根的路径"))],
      confirmLabel: "生成快照",
      path: "/api/snapshot",
      payload: () => ({ scope: state.scope, repo: state.repo, root: qs("#s-root")?.value.trim() || "." }),
      signal: writeSignal,
      success: (result) => `快照完成：${num(result.files)} 个文件，${num(result.symbols)} 个符号`,
      done: reload,
    });
  const deleteScope = () => {
    if (!canWrite()) {
      toast("只读模式：未执行任何写操作", { kind: "warn" });
      return;
    }
    const input = textInput("d-confirm", "", `输入 ${state.scope} 以确认`);
    openDialog({
      title: "删除作用域",
      body: h(
        "div",
        { class: "stack" },
        h("div", { class: "alert alert-warn" }, h("div", {}, "该操作会删除该作用域内全部来源与索引，且不可撤销。")),
        field("d-confirm", "确认 scope 名称", input),
      ),
      footer: (close) => {
        const button = h(
          "button",
          {
            class: "btn btn-danger",
            disabled: true,
            onclick: async () => {
              try {
                await api.post("/api/scope/delete", { scope: state.scope, repo: state.repo, confirm: input.value.trim() }, { signal: writeSignal });
                close();
                toast(`已删除作用域 ${state.scope}`, { kind: "ok" });
                reload();
              } catch (error) {
                toast(describeError(error), { kind: "bad" });
              }
            },
          },
          "删除作用域",
        );
        input.addEventListener("input", () => {
          button.disabled = input.value.trim() !== state.scope;
        });
        return [h("button", { class: "btn btn-ghost", onclick: close }, "取消"), button];
      },
    });
  };
  replace(
    body,
    h(
      "div",
      { class: "stack" },
      guard,
      guard
        ? null
        : h(
            "div",
            { class: "stack" },
            sectionTitle("遗忘与恢复", { hint: "信任度淘汰条目并支持随时恢复" }),
            h(
              "div",
              { class: "row" },
              h("button", { class: "btn", onclick: forget }, icon("trash", { size: 15 }), "遗忘淘汰"),
              h("button", { class: "btn", onclick: restore }, icon("eye", { size: 15 }), "恢复条目"),
            ),
            sectionTitle("向量重建", { hint: "补齐缺失向量并重发布" }),
            h("div", { class: "row" }, h("button", { class: "btn", onclick: reindex }, icon("refresh", { size: 15 }), "重建索引")),
            sectionTitle("仓库快照", { hint: "保存符号快照供锚点定位" }),
            h("div", { class: "row" }, h("button", { class: "btn", onclick: snapshot }, icon("folder", { size: 15 }), "生成快照")),
            sectionTitle("作用域删除", { hint: "不可撤销" }),
            h("div", { class: "row" }, h("button", { class: "btn btn-danger", onclick: deleteScope }, icon("trash", { size: 15 }), "删除当前 scope")),
          ),
    ),
  );
}
