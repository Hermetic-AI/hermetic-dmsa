import { h, replace } from "../dom.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { openDrawer } from "../components/drawer.js";
import { tabs } from "../components/tabs.js";
import { canWrite } from "../store.js";
import {
  client,
  head,
  field,
  input,
  integer,
  button,
  link,
  plus,
  target,
  isPreviewMode,
  previewBanner,
  proxy,
  failure,
  code,
  textOf,
} from "./experiment-contracts.js";
import { readDemoState, writeDemoState, samples } from "./experiment-preview.js";
export async function render(ctx) {
  const ctrl = new AbortController(),
    c = client(ctrl.signal),
    root = h("div", { class: "stack" });
  root.destroy = () => ctrl.abort();
  const id = ctx.params.datasetId,
    demo = isPreviewMode(ctx),
    path = "/datasets/" + encodeURIComponent(id);
  const url = (s) =>
    target(
      ctx,
      "/runs?new=1&dataset=" + encodeURIComponent(id) + (s ? "&split=" + encodeURIComponent(s) : ""),
    );
  const splitTab = ctx.query.tab === "splits";
  try {
    const ds = demo ? readDemoState().datasets.find((x) => x.id === id) : await c.dataset(id);
    if (!ds) throw Error("找不到这个数据集。");
    const box = h("div");
    root.append(
      head(ds.name, ds.storage === "import"
        ? [ds.source_path, "已导入 " + ds.total_cases + " 题", ds.format === "fh" ? "FH · " + ds.part + " · " + ds.keyword_cases + " 题用关键词作参考" : "标准化副本"].join(" · ")
        : ds.source_path, link("数据集中心", target(ctx, "/datasets")), link("发起对比", url(ds.storage === "import" ? "导入全量" : ""))),
    );
    if (demo) root.append(previewBanner(ctx, "/datasets"));
    root.append(
      tabs({
        items: [
          { id: "preview", label: "样本预览" },
          { id: "splits", label: "切片管理", count: ds.splits.length },
        ],
        active: splitTab ? "splits" : "preview",
        onChange: (tab) => ctx.navigate(target(ctx, path + "?tab=" + tab)),
      }),
      box,
      proxy(),
    );

    function create() {
      const name = input("", { placeholder: "例如 smoke-20", required: true }),
        count = input("", { type: "number", min: 1, placeholder: "留空表示全量" }),
        seed = integer(42, -Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER),
        message = h("div");
      const save = button(
        "创建切片",
        async () => {
          if (!name.reportValidity() || !count.reportValidity() || (count.value && !seed.reportValidity()))
            return;
          const data = {
            name: name.value.trim(),
            count: count.value ? +count.value : null,
            seed: count.value ? +seed.value : null,
          };
          save.disabled = true;
          save.textContent = "创建中…";
          try {
            if (!data.name || ds.splits.some((x) => x.name === data.name))
              throw Error("请填写不重复的切片名称。");
            if (demo) {
              if (data.count > ds.total_cases) throw Error("条数不能超过数据集大小。");
              ds.splits.push({ ...data, count: data.count ?? ds.total_cases });
              writeDemoState(readDemoState());
            } else await c.split(id, data);
            ctx.refresh();
          } catch (e) {
            replace(message, failure(e));
            save.disabled = false;
            save.textContent = "创建切片";
          }
        },
        true,
      );
      openDrawer({
        title: "新建切片",
        subtitle: ds.name,
        body: h(
          "div",
          { class: "stack" },
          field("切片名称", name),
          field("样本条数", count),
          field("随机种子", seed, "全量时按原顺序保留所有样本。"),
          message,
        ),
        footer: (close) => [button("取消", close), save],
      });
    }
    if (splitTab) {
      replace(
        box,
        panel({
          title: "命名切片",
          subtitle: "同一切片固定样本和顺序。",
          actions: button(plus("新建切片"), create, true, { disabled: !demo && !canWrite() }),
          body: dataTable({
            rows: ds.splits,
            columns: [
              { key: "name", label: "切片名称" },
              { key: "count", label: "样本数" },
              { key: "seed", label: "随机种子", render: (x) => x.seed ?? "全量" },
              { key: "action", label: "操作", render: (x) => link("发起对比", url(x.name)) },
            ],
          }),
        }),
      );
    } else {
      const rows = demo
        ? ds.samples || samples().map(({ wrong, ...row }) => row)
        : (await c.preview(id)).items;
      const table = h("div"),
        search = input("", { type: "search", placeholder: "搜索样本、类别或问题", oninput: draw });
      function draw() {
        const query = search.value.trim().toLowerCase();
        const filtered = rows.filter((row) =>
          [row.case_id, row.query, row.category, textOf(row.ground_truth)]
            .join(" ")
            .toLowerCase()
            .includes(query),
        );
        function show(row) {
          openDrawer({
            title: row.case_id,
            subtitle: row.category,
            width: 620,
            body: h(
              "div",
              { class: "stack" },
              h("strong", {}, row.query),
              h("div", { class: "xp-dimension" }, "参考答案", h("strong", {}, textOf(row.ground_truth))),
              row.sessions.map((session, i) =>
                h(
                  "div",
                  { class: "stack" },
                  h("strong", {}, "会话 " + (i + 1)),
                  Array.isArray(session)
                    ? session.map((t) =>
                        h(
                          "blockquote",
                          { class: "xp-memory" },
                          (t.role === "user" ? "用户" : t.role || "记录") + " · " + textOf(t.content ?? t),
                        ),
                      )
                    : code(session),
                ),
              ),
              h("details", {}, h("summary", {}, "标准样本 JSON"), code(row)),
            ),
          });
        }
        replace(
          table,
          dataTable({
            rows: filtered,
            onRowClick: show,
            columns: [
              {
                key: "case_id",
                label: "样本 ID",
                render: (x) =>
                  button(x.case_id, (e) => {
                    e.stopPropagation();
                    show(x);
                  }),
              },
              { key: "category", label: "类别" },
              {
                key: "query",
                label: "问题",
                render: (x) => h("span", { class: "xp-query", title: x.query }, x.query),
              },
              { key: "ground_truth", label: "参考答案", render: (x) => textOf(x.ground_truth) },
            ],
          }),
        );
      }
      replace(
        box,
        panel({
          title: "标准化样本",
          subtitle: "在前 " + rows.length + " 条样本中搜索，点击查看原始对话。",
          actions: search,
          body: table,
          foot: h("details", {}, h("summary", {}, "字段映射"), code(ds.field_mapping || {})),
        }),
      );
      draw();
    }
  } catch (e) {
    root.append(failure(e), link("返回数据集中心", target(ctx, "/datasets")));
  }
  return root;
}
