import { h, replace } from "../dom.js";
import { icon } from "../icons.js";
import { canWrite } from "../store.js";
import { openDrawer, openDialog, closeDrawer } from "../components/drawer.js";
import {
  button,
  code,
  field,
  input,
  isPreviewMode,
  option,
  target,
  failure,
} from "./experiment-contracts.js";
import { readDemoState, writeDemoState } from "./experiment-preview.js";
import { keys, labels, standard, groups, infer, prepare } from "./dataset-formats.js";
import { directory, readText, records, verifyFolder } from "./dataset-files.js";

const hint = (text) => h("small", { class: "muted" }, text);
const example = {
  case_id: "001",
  sessions: [[{ role: "user", content: "我喜欢科幻小说。" }]],
  query: "我喜欢哪类小说？",
  ground_truth: "科幻",
  category: "阅读偏好",
};
const template = () =>
  h(
    "a",
    {
      class: "link",
      download: "memory-example.jsonl",
      href:
        "data:application/octet-stream;charset=utf-8," + encodeURIComponent(JSON.stringify(example) + "\n"),
    },
    "下载标准样例",
  );

export function helpButton() {
  return button(
    "?",
    () =>
      openDialog({
        title: "数据集导入指南",
        body: h(
          "div",
          { class: "stack ds-guide" },
          h("strong", {}, "1. 选择来源"),
          "单个文件和文件夹都支持 UTF-8 JSON 或 JSONL。每次选择一个主文件。文件夹可选配 manifest.json、字段规范、分组索引和质量报告，没有清单也能导入。辅助文件只在浏览器核对，请保留原件。",
          "引用路径适合已整理成一条一题的大文件。填写控制台允许目录里的路径，保留原文件，然后在详情页创建切片。",
          h("strong", {}, "2. 核对记录结构"),
          "一条一题的记录自带问题和答案。一条多题的记录包含一段共享对话和一个问题列表，系统会拆成独立题目。分组来自文件里的实际值。字段名不同时可展开字段映射。",
          "例如 $.messages 表示从当前记录读取 messages。多题模式的问题、答案、子题编号和关键词相对于每个子题填写。题号由记录编号和子题编号组成，未提供子题编号时使用顺序号。",
          code(example),
          template(),
          h("strong", {}, "3. 检查并确认"),
          "示例模式只在本标签页处理。切换到真实导入后，校验会发送所选分组的题目到当前控制台。核对参考答案、跳过数和分组，再点「导入」保存并创建固定切片。",
          "关键词只能作为近似参考文本。没有答案的行为题不能用问答分数评价。请先脱敏。导入不会自动发起评测。",
        ),
        footer: (close) => [button("知道了", close, true)],
      }),
    false,
    { class: "btn ds-help", title: "导入指南", "aria-label": "查看数据集导入指南" },
  );
}

function summary(result, demo, allowed) {
  const n = result.total_cases;
  return h(
    "div",
    { class: "stack" },
    h(
      "div",
      { class: "ds-ok" },
      icon("check", { size: 16 }),
      demo ? "本机预览通过 · 未导入" : allowed ? "校验通过 · 等待确认" : "校验通过 · 只读，尚未导入",
    ),
    n != null
      ? h(
          "div",
          { class: "ds-note" },
          h("strong", {}, "所选范围共 " + (n + result.no_answer) + " 道题，其中 " + n + " 道可做问答对比。"),
          result.no_answer ? h("div", {}, "跳过 " + result.no_answer + " 道无参考答案的题。") : null,
          result.keyword_cases ? h("div", {}, result.keyword_cases + " 道用关键词近似评分。") : null,
          hint(
            "共 " +
              result.records +
              " 条记录，其他分组 " +
              result.other_split +
              " 条，所选范围无题记录 " +
              result.no_probe +
              " 条。",
          ),
        )
      : "已检查前 " + result.items.length + " 题。",
    result.bundle
      ? h(
          "div",
          { class: "ds-bundle" },
          h("strong", {}, result.bundle.verified ? "文件夹核对通过" : "文件夹信息"),
          result.bundle.lines.map((line) => h("div", {}, line)),
        )
      : null,
    hint(
      demo
        ? "这里只展示前 " + result.items.length + " 题。要长期保存，请点「切换到真实导入」。"
        : "下面展示前 " + result.items.length + " 题。",
    ),
    result.items.map((row, i) =>
      h(
        "details",
        { class: "ds-sample", open: i === 0 },
        h("summary", {}, row.case_id + " · " + row.query),
        h(
          "div",
          {},
          "参考答案　",
          typeof row.ground_truth === "string" ? row.ground_truth : JSON.stringify(row.ground_truth),
        ),
        hint("类别　" + row.category),
        h("details", {}, h("summary", {}, "查看标准字段与对话"), code(row)),
      ),
    ),
  );
}

// 从示例切换时只在本页短暂保留选择，不将文件写入 URL 或浏览器缓存。
let pending;
export function register(ctx, c, path = "") {
  const demo = isPreviewMode(ctx),
    allowed = demo || canWrite();
  const resume = !demo && ctx.query?.import === "1" && !path ? pending : null;
  if (resume) pending = null;
  let mode = "",
    folder = null,
    selected = null,
    rows = [],
    checked = null,
    busy = false,
    autoName = "";
  const name = input("", { placeholder: "例如 阅读偏好 · 验证集", required: true });
  const source = input(path, { placeholder: "例如 datasets/questions.jsonl", oninput: reset });
  const modes = h("div", { class: "ds-modes" }),
    where = h("div"),
    notice = h("div", { class: "ds-notice", role: "alert" });
  const pane = h("div", { "aria-live": "polite" });
  const picker = input("", {
    type: "file",
    accept: ".json,.jsonl",
    class: "ds-file",
    "aria-label": "选择数据文件",
  });
  const folderPicker = input("", {
    type: "file",
    webkitdirectory: true,
    multiple: true,
    class: "ds-file",
    "aria-label": "选择数据集文件夹",
  });
  const fileLabel = h("strong");
  const main = h("select", { class: "select", onchange: () => selectMain(main.value) });
  const mainField = field("主数据文件", main, "每次导入一个文件。清单和校验材料只在浏览器核对。");
  const shape = h(
    "select",
    {
      class: "select",
      onchange: () => {
        drawFields();
        reset();
      },
    },
    option("flat", "一条记录一道题"),
    option("nested", "一条记录多道题"),
  );
  const shapeField = field("记录结构", shape);
  const part = h("select", {
    class: "select",
    onchange: () => {
      suggestName();
      reset();
    },
  });
  const subset = field("数据分组", part, "分组来自所选文件。只会导入当前范围内有参考答案的题目。");
  const mapping = h("details", { class: "ds-map" });
  const fields = Object.fromEntries(
    Object.keys(labels).map((k) => [k, input("", { class: "input mono", oninput: reset })]),
  );
  const paths = () => Object.fromEntries(Object.entries(fields).map(([k, f]) => [k, f.value.trim()]));
  const save = button("", submit, !demo),
    check = button("校验并预览", inspect);
  const switchMode = button(
    "切换到真实导入",
    () => {
      if (busy) return;
      const next = {
        mode,
        selected,
        folder,
        main: main.value,
        name: name.value,
        part: part.value,
        shape: shape.value,
        paths: paths(),
      };
      pending = next;
      setTimeout(() => {
        if (pending === next) pending = null;
      }, 30000);
      ctx.navigate("/datasets?import=1");
    },
    true,
  );
  const form = h(
    "fieldset",
    { class: "ds-form stack" },
    modes,
    where,
    mainField,
    h("div", { class: "ds-line" }, field("数据集名称", name), shapeField),
    subset,
    mapping,
    h("div", { class: "ds-bar" }, h("strong", {}, "校验结果"), check),
    pane,
  );
  function lock(value) {
    busy = form.disabled = value;
    switchMode.disabled = value;
    save.disabled = value || !checked || !allowed;
  }
  function reset() {
    checked = null;
    save.disabled = true;
    save.textContent = demo ? "仅保存到示例" : mode === "path" ? "注册引用" : "确认导入";
    replace(notice);
    replace(
      pane,
      hint(
        mode === "path"
          ? "路径引用只预览前 3 题。"
          : selected
            ? "已读取 " + rows.length + " 条记录，请点击「校验并预览」。"
            : folder
              ? "请选择主数据文件。"
              : "等待选择文件或文件夹。",
      ),
    );
  }
  function showError(e) {
    replace(notice);
    const msg = /dataset root/.test(e.message)
      ? "请检查允许目录和路径，或直接选择文件。"
      : e.status === 404
        ? "后端未提供当前接口，请检查控制台版本。"
        : (!e.status || e.status === 400) && /[\u4e00-\u9fff]/.test(e.message)
          ? e.message
          : null;
    replace(
      pane,
      h(
        "div",
        { class: "ds-fail", role: "alert" },
        h("strong", {}, checked ? "保存失败" : "校验未通过 · 没有导入任何数据"),
        msg || failure(e),
      ),
    );
    pane.scrollIntoView?.({ block: "nearest" });
  }
  function suggestName() {
    if (!selected || (name.value && name.value !== autoName)) return;
    const base = folder ? selected.webkitRelativePath.split("/")[0] : selected.name.replace(/\.jsonl?$/i, "");
    name.value = autoName = base + (part.value ? " · " + part.value : "");
  }
  function drawGroups(preferred) {
    const values = groups(rows, fields.split.value.trim());
    replace(
      part,
      option("", "全部记录"),
      values.map((x) => option(x, x)),
    );
    subset.hidden = !values.length;
    part.value = values.includes(preferred)
      ? preferred
      : values.find((x) => /^(dev|validation|valid)$/i.test(x)) || "";
    if (preferred === "") part.value = "";
    suggestName();
  }
  fields.split.addEventListener("change", () => {
    try {
      drawGroups();
      reset();
    } catch (e) {
      showError(e);
    }
  });
  function drawFields() {
    const multi = shape.value === "nested";
    shapeField.hidden = mode === "path";
    mapping.hidden = !selected && mode !== "path";
    const top = multi
      ? ["case_id", "sessions", "category", "questions", "split"]
      : mode === "path"
        ? keys
        : [...keys, "split"];
    const grid = (ks) =>
      h(
        "div",
        { class: "form-grid" },
        ks.map((k) => field(labels[k] + " · " + k, fields[k])),
      );
    replace(
      mapping,
      h("summary", {}, "查看或调整字段映射"),
      hint("例如 $.messages 表示读取记录中的 messages。"),
      grid(top),
      multi
        ? [h("strong", {}, "每道子题的字段"), grid(["query", "ground_truth", "question_id", "keywords"])]
        : null,
    );
  }
  function choose(next) {
    if (next === mode) return;
    mode = next;
    folder = null;
    selected = null;
    rows = [];
    if (name.value === autoName) name.value = autoName = "";
    picker.value = folderPicker.value = "";
    mainField.hidden = subset.hidden = true;
    shape.value = "flat";
    mapping.open = false;
    for (const [k, f] of Object.entries(fields)) f.value = standard[k] || "";
    const options = [
      ["file", "单个文件", "file"],
      ["folder", "文件夹", "folder"],
    ];
    if (!demo) options.push(["path", "引用路径", "folder"]);
    replace(
      modes,
      ...options.map(([id, label, glyph]) =>
        button([icon(glyph, { size: 16 }), label], () => choose(id), false, {
          "aria-pressed": String(id === mode),
        }),
      ),
    );
    fileLabel.textContent = mode === "folder" ? "选择包含数据文件的文件夹" : "选择 JSON 或 JSONL 文件";
    replace(
      where,
      mode === "path"
        ? field("本地文件路径", source, "适用于一条一题。填写控制台允许目录内的路径，原文件需保留。")
        : h(
            "div",
            { class: "stack" },
            h(
              "label",
              { class: "ds-pick" },
              mode === "folder" ? folderPicker : picker,
              icon("upload", { size: 23 }),
              fileLabel,
              hint(demo ? "只在本机浏览器中处理。" : "点击校验后，只向当前控制台发送所选范围的题目。"),
            ),
            h("div", { class: "ds-bar" }, hint("UTF-8 · JSON 或 JSONL · 单文件最大 32 MiB"), template()),
          ),
    );
    drawFields();
    reset();
  }
  async function selectMain(key, restore) {
    selected = null;
    rows = [];
    subset.hidden = true;
    drawFields();
    reset();
    const file = folder ? folder.paths.get(key) : restore?.selected || picker.files[0];
    if (!file) return;
    lock(true);
    try {
      if (!/\.jsonl?$/i.test(file.name)) throw Error("请选择 JSON 或 JSONL 文件。");
      rows = records(await readText(file), file.name);
      const first = rows[0];
      if (first && ((first.counts && first.schema_version && !first.query) ||
          (first.split && Object.keys(first).every(k => /_id$|^id$|^split$|_groups$/.test(k)))))
        throw Error("这是清单或分组索引，缺少完整题目。请选择包含对话和问题的主文件。");
      const detected = infer(rows);
      const autoPaths = restore?.paths || detected.paths;
      for (const [k, f] of Object.entries(fields)) f.value = autoPaths[k] || "";
      shape.value = restore?.shape || (detected.nested ? "nested" : "flat");
      selected = file;
      fileLabel.textContent =
        (folder ? file.webkitRelativePath.split("/")[0] : file.name) +
        " · " +
        (file.size / 1048576).toFixed(2) +
        " MiB";
      drawGroups(restore?.part);
      if (restore?.name) name.value = restore.name;
      drawFields();
      reset();
    } catch (e) {
      fileLabel.textContent = "点击重新选择";
      selected = null;
      showError(e);
    } finally {
      lock(false);
    }
  }
  function selectDirectory(files, restore) {
    folder = null;
    selected = null;
    rows = [];
    mainField.hidden = subset.hidden = true;
    drawFields();
    reset();
    try {
      folder = directory(files);
      fileLabel.textContent = "已选择文件夹 · " + folder.candidates.length + " 个候选文件";
      replace(
        main,
        option("", "请选择含题目的文件"),
        folder.candidates.map((p) => option(p, p)),
      );
      main.value = restore?.main || folder.initial;
      mainField.hidden = false;
      selectMain(main.value, restore);
    } catch (e) {
      fileLabel.textContent = "点击重新选择";
      showError(e);
    }
  }
  folderPicker.onchange = () => selectDirectory(folderPicker.files);
  picker.onchange = () => selectMain("");
  async function inspect() {
    if (busy) return;
    if (mode !== "path" && !selected && pane.querySelector(".ds-fail")) {
      pane.scrollIntoView?.({ block: "nearest" });
      return;
    }
    reset();
    lock(true);
    check.textContent = "校验中…";
    replace(pane, "正在检查数据…");
    try {
      let data, result;
      const config = { nested: shape.value === "nested", paths: paths(), part: part.value };
      if (mode === "path") {
        if (!source.value.trim() || keys.some((k) => !config.paths[k])) throw Error("请填写路径和字段映射。");
        data = {
          source_path: source.value.trim(),
          field_mapping: Object.fromEntries(keys.map((k) => [k, config.paths[k]])),
        };
        result = await c.checkDataset(data);
      } else {
        if (!selected) throw Error("请先选择包含题目的主文件。");
        const bundle = folder ? await verifyFolder(folder, main.value, rows, config) : null;
        const prepared = prepare(rows, config, selected.name);
        data = prepared.data;
        result = { ...prepared.summary, bundle };
        if (!demo) {
          const response = await c.checkDataset(data);
          if (response.total_cases !== result.total_cases)
            throw Error("本机和控制台题数不一致，请核对字段。");
          result.items = response.items;
        }
      }
      replace(pane, summary(result, demo, allowed));
      checked = { data, result };
      if (mode !== "path" && !demo) save.textContent = "导入 " + result.total_cases + " 题";
      pane.querySelector(".ds-ok")?.scrollIntoView?.({ block: "nearest" });
    } catch (e) {
      showError(e);
    } finally {
      check.textContent = "校验并预览";
      lock(false);
    }
  }
  async function submit() {
    if (!checked || !allowed || busy || !name.reportValidity()) return;
    if (!name.value.trim()) return showError(Error("请填写名称。"));
    lock(true);
    replace(notice, "正在保存…");
    try {
      const { data, result } = checked;
      data.name = name.value.trim();
      let saved;
      if (demo) {
        saved = {
          id: "local-" + Date.now(),
          name: data.name,
          source_path: data.filename,
          field_mapping: data.field_mapping,
          total_cases: result.items.length,
          splits: [],
          samples: result.items,
        };
        const state = readDemoState();
        state.datasets.unshift(saved);
        writeDemoState(state);
      } else saved = mode === "path" ? await c.register(data) : await c.importDataset(data);
      closeDrawer();
      ctx.navigate(target(ctx, "/datasets/" + encodeURIComponent(saved.id)));
    } catch (e) {
      showError(e);
      lock(false);
    }
  }
  choose(path ? "path" : resume?.mode || "file");
  openDrawer({
    width: 680,
    title: h("div", { class: "row-tight" }, demo ? "预览数据集" : "导入数据集", helpButton()),
    subtitle: demo
      ? "示例模式 · 只在浏览器查看，可带着文件切换到真实导入。"
      : allowed
        ? "按内容识别题目结构，核对后保存。"
        : "只读模式 · 可校验，保存需启用 --allow-writes。",
    body: form,
    footer: (close) => [notice, button("取消", close), save, demo ? switchMode : null],
  });
  if (resume?.folder) selectDirectory([...resume.folder.paths.values()], resume);
  else if (resume?.selected) selectMain("", resume);
}
