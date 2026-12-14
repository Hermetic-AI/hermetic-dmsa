// 治理视图共用：写能力守卫、表单控件、分区加载与写操作确认对话框。

import { h, replace } from "../dom.js";
import { api, describeError } from "../api.js";
import { openDialog } from "../components/drawer.js";
import { skeleton } from "../components/skeleton.js";
import { toast } from "../components/toast.js";
import { canWrite } from "../store.js";
import { percent } from "../format.js";

/** 写能力关闭时返回说明性告警（写入口必须由它整体替换）；开启时返回 null。 */
export function writeGuard() {
  return canWrite()
    ? null
    : h("div", { class: "alert alert-warn" }, h("div", {}, "控制台当前为只读模式：写操作需要以 --allow-writes 启动，因此这里不提供任何写入口。"));
}

/** 标签 + 控件。 */
export function field(id, label, node) {
  return h("div", { class: "field" }, h("label", { class: "field-label", for: id }, label), node);
}

/** 单行文本输入。 */
export function textInput(id, value = "", placeholder = "") {
  return h("input", { class: "input", id, value, placeholder });
}

/** 数值输入。 */
export function numberInput(id, value, { min = 0, max = 100000, placeholder = "" } = {}) {
  return h("input", { class: "input", id, type: "number", min, max, value, placeholder });
}

/** 下拉选择。 */
export function selectInput(id, options) {
  return h("select", { class: "select", id }, options.map((option) => h("option", { value: option.id, selected: option.selected }, option.label)));
}

/** 0..1 比率显示；null 表示没有样本，如实留空。 */
export function rate(value) {
  return value === null || value === undefined ? "—" : percent(value);
}

/** 把 JSON 列表列还原成数组；非法内容按空处理。 */
export function listOf(value) {
  try {
    const parsed = JSON.parse(String(value || "[]"));
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

/** 骨架 → 加载 → 失败告警；被取消的加载不覆盖当前内容。 */
export async function loadSection(body, loader) {
  replace(body, skeleton({ rows: 5, height: 20 }));
  try {
    replace(body, await loader());
  } catch (error) {
    if (error?.name === "AbortError") return;
    replace(body, h("div", { class: "alert alert-bad" }, h("div", {}, describeError(error))));
  }
}

/**
 * 打开确认对话框并执行一次写操作：校验通过后 POST，成功提示并回调 done。
 * 只读模式下直接拒绝，不会发出任何写请求。
 */
export function confirmAction({ title, description = "", fields = [], confirmLabel = "确认", danger = false, path, payload, validate, signal, success, done }) {
  if (!canWrite()) {
    toast("只读模式：未执行任何写操作", { kind: "warn" });
    return;
  }
  openDialog({
    title,
    body: h("div", { class: "stack" }, description ? h("p", { class: "muted" }, description) : null, fields),
    footer: (close) => [
      h("button", { class: "btn btn-ghost", onclick: close }, "取消"),
      h(
        "button",
        {
          class: danger ? "btn btn-danger" : "btn btn-primary",
          onclick: async () => {
            const problem = validate ? validate() : "";
            if (problem) {
              toast(problem, { kind: "warn" });
              return;
            }
            try {
              const result = await api.post(path, payload(), { signal });
              close();
              toast(typeof success === "function" ? success(result) : success || "操作完成", { kind: "ok" });
              if (done) done(result);
            } catch (error) {
              toast(describeError(error), { kind: "bad" });
            }
          },
        },
        confirmLabel,
      ),
    ],
  });
}
