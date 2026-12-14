// 清单构建器视图：清单列表、JSON 编辑、校验、保存/新建/导出与干扰项生成。

import { h, replace } from "../dom.js";
import { api, abortScope, describeError } from "../api.js";
import { num, bytes } from "../format.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { toast } from "../components/toast.js";
import { icon } from "../icons.js";
import { canWrite } from "../store.js";
import {
  KINDS,
  MODES,
  READONLY_HINT,
  field,
  errorBox,
  numberInput,
  download,
  manifestColumns,
  distractorForm,
  distractorResult,
} from "./dataset-builder-shared.js";

export const meta = {
  title: "清单构建器",
  group: "数据集",
  description: "合成任务清单的编辑、校验与干扰项生成",
};

export async function render(ctx) {
  const scope = abortScope();
  const writable = canWrite();
  const state = { items: [], total: 0, root: "", manifestId: ctx.query.id || "", manifest: null };
  const manifestUrl = (id) => `/api/manifests/${encodeURIComponent(id)}`;

  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const bento = h("div", { class: "bento" });
  const listBox = h("div", { class: "stack" });
  const statusLine = h("div", { class: "muted" }, "尚未载入清单。");
  const msgBox = h("div", { class: "stack" });
  const resultBox = h("div", { class: "stack" });
  const editor = h("textarea", {
    class: "textarea mono",
    id: "mb-editor",
    spellcheck: "false",
    style: "min-height:380px",
    placeholder: '{ "schema_version": 1, "dataset": "...", "license": "...", "noise_counts": {...}, "tasks": [...] }',
  });
  const slugInput = h("input", { class: "input mono", id: "mb-slug", placeholder: "清单 ID（slug，新建时必填）" });
  const taskInput = h("input", { class: "input mono", id: "mb-task", list: "mb-task-list", placeholder: "任务 ID" });
  const taskList = h("datalist", { id: "mb-task-list" });
  const countInput = numberInput("mb-count", 10, 1, 50);
  const seedInput = numberInput("mb-seed", 17, 0, 999999);
  const modeSelect = h("select", { class: "select", id: "mb-mode" }, MODES.map((option) => h("option", { value: option.id }, option.label)));
  const kindBoxes = KINDS.map((kind) => h("input", { type: "checkbox", value: kind.id, checked: true }));

  const setError = (text) => replace(msgBox, h("div", { class: "alert alert-bad" }, h("div", {}, text)));
  const setOk = (text) => replace(msgBox, h("div", { class: "alert alert-ok" }, h("div", {}, text)));
  const fail = (text) => replace(resultBox, errorBox(new Error(text)));

  const parse = () => {
    const raw = editor.value.trim();
    if (!raw) {
      setError("编辑器内容为空，先载入或粘贴一份清单 JSON。");
      return null;
    }
    let value;
    try {
      value = JSON.parse(raw);
    } catch (error) {
      setError(`JSON 解析失败：${error.message}`);
      return null;
    }
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      setError("清单必须是一个 JSON 对象（schema_version: 1）。");
      return null;
    }
    return value;
  };

  const syncTasks = () => {
    replace(taskList, (state.manifest?.tasks || []).map((task) => h("option", { value: String(task.id) })));
  };

  const drawList = () => {
    replace(
      listBox,
      dataTable({
        dense: true,
        maxHeight: 480,
        rowKey: (row) => row.manifest_id,
        selectedKey: state.manifestId,
        onRowClick: (row) => load(row.manifest_id),
        columns: manifestColumns(),
        rows: state.items,
        empty: emptyState({
          title: "还没有清单",
          hint: writable ? "在右侧编辑器里写好 JSON，然后点“新建”。" : "开启 --allow-writes 后可以在这里创建清单。",
        }),
      }),
      h("div", { class: "muted" }, `共 ${num(state.total)} 个清单 · 目录 ${state.root || "—"}`),
    );
  };

  const refreshList = async () => {
    try {
      const data = await api.get("/api/manifests", { signal: scope.signal });
      state.items = data.items || [];
      state.total = data.total || 0;
      state.root = data.root || "";
      drawList();
    } catch (error) {
      replace(listBox, errorBox(error));
    }
  };

  const load = async (manifestId) => {
    state.manifestId = manifestId;
    state.manifest = null;
    drawList();
    syncTasks();
    replace(msgBox, skeleton({ rows: 2, height: 18 }));
    try {
      const data = await api.get(`${manifestUrl(manifestId)}/export`, { signal: scope.signal });
      state.manifest = data.manifest;
      editor.value = JSON.stringify(data.manifest, null, 2);
      replace(statusLine, `已载入 ${data.manifest_id} · ${data.path} · ${bytes(data.bytes)}`);
      replace(msgBox);
      syncTasks();
    } catch (error) {
      editor.value = "";
      replace(statusLine, `未能载入 ${manifestId}`);
      replace(msgBox, errorBox(error));
    }
  };

  const exportJson = async () => {
    if (!state.manifestId) {
      setError("先在左侧选择一个清单再导出。");
      return;
    }
    try {
      const data = await api.get(`${manifestUrl(state.manifestId)}/export`, { signal: scope.signal });
      download(data.filename, JSON.stringify(data.manifest, null, 2));
      toast(`已导出 ${data.filename}`, { kind: "ok" });
    } catch (error) {
      setError(describeError(error));
    }
  };

  const save = async () => {
    if (!canWrite()) return;
    const manifest = parse();
    if (!manifest) return;
    if (!state.manifestId) {
      setError("先在左侧选择一个清单；创建新清单请用“新建”。");
      return;
    }
    try {
      const data = await api.put(manifestUrl(state.manifestId), { manifest }, { signal: scope.signal });
      setOk(`已保存 ${data.manifest_id}：${num(data.tasks)} 个任务、${num(data.distractors)} 条干扰项、${bytes(data.bytes)}。`);
      toast(`已保存 ${data.manifest_id}`, { kind: "ok" });
      await refreshList();
    } catch (error) {
      setError(describeError(error));
    }
  };

  const create = async () => {
    if (!canWrite()) return;
    const manifest = parse();
    if (!manifest) return;
    const slug = slugInput.value.trim();
    if (!slug) {
      setError("清单 ID 不能为空。");
      return;
    }
    try {
      const data = await api.post("/api/manifests", { manifest_id: slug, manifest }, { signal: scope.signal });
      slugInput.value = "";
      toast(`已创建 ${data.manifest_id}`, { kind: "ok" });
      await refreshList();
      await load(data.manifest_id);
    } catch (error) {
      setError(describeError(error));
    }
  };

  const generate = async () => {
    if (!canWrite()) return;
    if (!state.manifestId) {
      fail("先在左侧选择一个清单。");
      return;
    }
    const taskId = taskInput.value.trim();
    const count = Number(countInput.value);
    const seed = Number(seedInput.value);
    if (!taskId) {
      fail("任务 ID 不能为空。");
      return;
    }
    if (!Number.isInteger(count) || count < 1 || count > 50) {
      fail("count 必须是 1 到 50 之间的整数。");
      return;
    }
    if (!Number.isInteger(seed) || seed < 0) {
      fail("seed 必须是非负整数。");
      return;
    }
    const kinds = kindBoxes.filter((box) => box.checked).map((box) => box.value);
    const body = { task_id: taskId, count, seed, mode: modeSelect.value };
    if (kinds.length) body.kinds = kinds;
    replace(resultBox, skeleton({ rows: 4, height: 20 }));
    try {
      const data = await api.post(`${manifestUrl(state.manifestId)}/distractors`, body, { signal: scope.signal });
      const exported = await api.get(`${manifestUrl(state.manifestId)}/export`, { signal: scope.signal });
      state.manifest = exported.manifest;
      editor.value = JSON.stringify(exported.manifest, null, 2);
      replace(statusLine, `已载入 ${exported.manifest_id} · ${exported.path} · ${bytes(exported.bytes)}`);
      syncTasks();
      replace(resultBox, distractorResult(data, (exported.manifest.tasks || []).find((task) => task.id === data.task_id)));
      await refreshList();
    } catch (error) {
      replace(resultBox, errorBox(error));
    }
  };

  const reload = h("button", { class: "btn btn-ghost", onclick: () => state.manifestId && load(state.manifestId) }, "重新载入");
  const exportButton = h("button", { class: "btn", onclick: exportJson }, icon("download", { size: 15 }), "导出");
  const writeToolbar = h(
    "div",
    { class: "toolbar" },
    field("清单 ID", "mb-slug", slugInput),
    h("button", { class: "btn btn-primary", onclick: save }, icon("check", { size: 15 }), "保存"),
    h("button", { class: "btn", onclick: create }, icon("plus", { size: 15 }), "新建"),
    exportButton,
    reload,
  );
  const readToolbar = h("div", { class: "toolbar" }, exportButton, reload);

  replace(
    head,
    h(
      "div",
      {},
      h("h1", {}, "清单构建器"),
      h(
        "p",
        { class: "lede" },
        "编辑 coding 合成任务清单 v1：保存与新建都会先过服务端校验；干扰项由种子确定性生成，同一 (seed, task_id) 永远得到同一批结果。",
      ),
    ),
    h(
      "div",
      { class: "actions" },
      h("button", { class: "btn", onclick: () => ctx.refresh() }, icon("refresh", { size: 15 }), "刷新"),
      h("a", { class: "btn btn-primary", href: "#/datasets" }, icon("datasets", { size: 15 }), "数据集注册表"),
    ),
  );

  root.append(head, bento);
  replace(bento, skeleton({ rows: 6, height: 96 }));
  bento.append(
    panel({ span: 4, title: "清单列表", subtitle: "点击任意行载入编辑器", body: listBox }),
    panel({
      span: 8,
      title: "JSON 编辑器",
      subtitle: "导出的是磁盘上已保存的版本；未保存的改动不会进入导出",
      body: [
        writable
          ? writeToolbar
          : [h("div", { class: "alert alert-warn" }, h("div", {}, READONLY_HINT)), readToolbar],
        statusLine,
        editor,
        msgBox,
      ],
    }),
    panel({
      span: 12,
      title: "干扰项生成器",
      subtitle: "生成结果会直接写回清单；kinds 全不选时使用全部类型",
      body: writable
        ? [
            ...distractorForm({ taskInput, taskList, countInput, seedInput, modeSelect, kindBoxes, onGenerate: generate }),
            resultBox,
          ]
        : [h("div", { class: "alert alert-warn" }, h("div", {}, READONLY_HINT)), resultBox],
    }),
  );

  await refreshList();
  if (state.manifestId) await load(state.manifestId);
  return root;
}
