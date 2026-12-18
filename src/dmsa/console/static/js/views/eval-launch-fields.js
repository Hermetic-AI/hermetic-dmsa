// 发起评测：模板参数表单字段构造与提交前的本地校验（单次启动与参数矩阵共用）。

import { h } from "../dom.js";

const OUTPUT_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.json$/;

/**
 * 按模板参数说明构造表单字段，返回 { node, read }。
 * @param {string} key 选项名
 * @param {Record<string, any>} spec 模板给出的选项说明
 * @param {{idPrefix?: string, disabled?: boolean}} [options] idPrefix 用于同页多份表单时避免 id 冲突
 * @returns {{node: HTMLElement, read: () => any}}
 */
export function buildField(key, spec, { idPrefix = "opt", disabled = false } = {}) {
  const id = `${idPrefix}-${key}`;
  const label = h("label", { class: "field-label", for: id }, key);
  const wrap = (control, hint, read) => ({
    read,
    node: h("div", { class: "field" }, label, control, hint ? h("div", { class: "dim" }, hint) : null),
  });
  if (spec.type === "enum") {
    const defaults = Array.isArray(spec.default) ? spec.default : [spec.default];
    const choices = (spec.choices || []).map((choice) => {
      const box = h("input", { type: "checkbox", value: choice, checked: defaults.includes(choice), disabled });
      return { value: choice, box, node: h("label", { class: "check" }, box, choice) };
    });
    return wrap(
      h("div", { class: "row-tight" }, choices.map((choice) => choice.node)),
      "可多选，至少选择一项",
      () => choices.filter((choice) => choice.box.checked).map((choice) => choice.value),
    );
  }
  if (spec.type === "int") {
    const input = h("input", {
      class: "input",
      id,
      type: "number",
      min: spec.min,
      max: spec.max,
      step: 1,
      value: spec.default ?? "",
      disabled,
    });
    return wrap(input, `整数，范围 ${spec.min}–${spec.max}`, () => Number.parseInt(input.value, 10));
  }
  if (spec.type === "int_list") {
    const input = h("input", {
      class: "input",
      id,
      value: (spec.default || []).join(", "),
      placeholder: "1, 5, 10",
      disabled,
    });
    return wrap(input, `逗号分隔整数，范围 ${spec.min}–${spec.max}`, () =>
      input.value
        .split(",")
        .map((item) => Number.parseInt(item.trim(), 10))
        .filter((item) => Number.isInteger(item)),
    );
  }
  const input = h("input", {
    class: "input",
    id,
    value: spec.default || "",
    placeholder: spec.type === "name" ? "console-run.json" : "benchmarks/…",
    disabled,
  });
  const hints = {
    name: "输出文件名，必须以 .json 结尾，写入 benchmarks/results",
    path: "仓库根目录内的相对路径，文件必须存在",
    dir: "数据集目录，必须位于允许的数据集根目录内且包含 arcs.jsonl",
  };
  const hint = spec.hint || hints[spec.type] || hints.path;
  return wrap(input, hint, () => input.value.trim());
}

/** 提交前的本地校验；返回空串表示通过。 */
export function validate(template, params) {
  for (const [key, spec] of Object.entries(template.options || {})) {
    const value = params[key];
    if (spec.type === "int") {
      if (!Number.isInteger(value)) return `${key} 必须是整数`;
      if (value < spec.min || value > spec.max) return `${key} 必须在 ${spec.min}–${spec.max} 之间`;
    } else if (spec.type === "enum") {
      if (!value.length) return `${key} 至少选择一项`;
    } else if (spec.type === "int_list") {
      if (!value.length) return `${key} 至少填写一个整数`;
      if (value.some((item) => item < spec.min || item > spec.max)) {
        return `${key} 的每个值都必须在 ${spec.min}–${spec.max} 之间`;
      }
    } else if (!value) {
      return `${key} 不能为空`;
    } else if (spec.type === "name" && !OUTPUT_NAME.test(value)) {
      return `${key} 必须是简单的 *.json 文件名`;
    }
  }
  return "";
}
