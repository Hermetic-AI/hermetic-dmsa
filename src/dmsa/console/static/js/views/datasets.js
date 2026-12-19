import { h, replace } from "../dom.js";
import { api } from "../api.js";
import { panel, stat } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/empty.js";
import { openDrawer } from "../components/drawer.js";
import { tabs } from "../components/tabs.js";
import { skeleton } from "../components/skeleton.js";
import { register, helpButton } from "./dataset-import.js";
import { readDemoState } from "./experiment-preview.js";
import {
  head,
  link,
  button,
  plus,
  input,
  code,
  client,
  target,
  previewBanner,
  isPreviewMode,
  failure,
  proxy,
} from "./experiment-contracts.js";
import {
  filesTable,
  keyPath,
  previewBody,
  breadcrumb,
  registryColumns,
  openEntry,
} from "./datasets-shared.js";

export async function render(ctx) {
  const ctrl = new AbortController(),
    c = client(ctrl.signal),
    demo = isPreviewMode(ctx);
  const body = h("div", { class: "stack" }, skeleton({ rows: 5 }));
  const root = h(
    "div",
    { class: "stack" },
    head(
      "数据集中心",
      "导入评测题或引用本机文件，用同一批题对比不同记忆系统。",
      demo ? null : previewBanner(ctx, "/datasets"),
      helpButton(),
      button(plus(demo ? "预览文件" : "导入数据集"), () => register(ctx, c), true),
    ),
    demo ? previewBanner(ctx, "/datasets") : null,
    body,
    proxy(),
  );
  root.destroy = () => ctrl.abort();
  try {
    const catalog = demo ? { registered: readDemoState().datasets } : await c.datasets();
    const registered = catalog.registered || [],
      items = catalog.items || [];
    const stats = h(
      "div",
      { class: "ds-stats" },
      stat({ label: "评测集", value: registered.length }),
      stat({ label: "固定切片", value: registered.reduce((n, x) => n + x.splits.length, 0) }),
      stat({ label: "本地清单", value: items.length }),
      stat({ label: "可用来源", value: items.filter((x) => x.available).length }),
    );
    const table = h("div"),
      tabsBox = h("div"),
      search = input(ctx.query.q || "", { type: "search", placeholder: "查找数据集", oninput: draw });
    let active = ctx.query.key || (!registered.length && items.length) ? "catalog" : "registered";
    function draw() {
      const source = active === "catalog";
      replace(
        tabsBox,
        tabs({
          items: [
            { id: "registered", label: "评测集", count: registered.length },
            { id: "catalog", label: "本地清单", count: items.length },
          ],
          active,
          onChange: (id) => {
            active = id;
            search.value = "";
            draw();
          },
        }),
      );
      const rows = (source ? items : registered).filter((r) =>
        [r.name, r.key, r.repo, r.source, r.path, r.source_path, r.note]
          .join(" ")
          .toLowerCase()
          .includes(search.value.trim().toLowerCase()),
      );
      replace(
        table,
        dataTable({
          rows,
          maxHeight: 540,
          onRowClick: (r) =>
            source ? browse(r) : ctx.navigate(target(ctx, "/datasets/" + encodeURIComponent(r.id))),
          columns: source
            ? registryColumns()
            : [
                { key: "name", label: "数据集名称", render: (x) => h("strong", {}, x.name) },
                {
                  key: "storage",
                  label: "来源",
                  render: (x) => (demo ? "示例" : x.storage === "import" ? "导入副本" : "路径引用"),
                },
                { key: "source_path", label: "文件", render: (x) => x.source_path?.split(/[\\/]/).pop() },
                { key: "total_cases", label: "样本数", render: (x) => x.total_cases ?? "—" },
                { key: "splits", label: "切片数", render: (x) => x.splits.length },
                {
                  key: "split",
                  label: "已冻结样本",
                  render: (x) =>
                    x.splits.map((s) => s.name + " · " + s.count + " 条").join(" / ") || "待创建",
                },
                {
                  key: "detail",
                  label: "操作",
                  render: (x) => link("查看详情", target(ctx, "/datasets/" + encodeURIComponent(x.id))),
                },
              ],
          empty: emptyState({
            title: search.value ? "没有匹配的结果" : source ? "暂无本地清单" : "尚未注册评测集",
            hint: source
              ? "这里保留原有清单的数据集和文件预览。"
              : "导入 JSON 或 JSONL 后会自动生成可用于对比的全量切片。",
          }),
        }),
      );
    }
    function browse(item) {
      const browser = h("div", { class: "stack" }),
        sample = h("div");
      openDrawer({
        title: item.key,
        body: h(
          "div",
          { class: "stack" },
          button("查看元数据", () => openEntry(item)),
          browser,
          sample,
        ),
      });
      async function show(path) {
        replace(sample, skeleton({ rows: 3 }));
        try {
          const data = await api.get("/api/datasets/" + keyPath(item.key) + "/preview", {
            signal: ctrl.signal,
            query: { path, limit: 10 },
          });
          const prefix = item.source === "vertical" ? "data/vertical-eval/" : "datasets/";
          const folder = item.path.replaceAll("\\", "/");
          const base =
            (folder.startsWith(prefix) || /^(?:[a-z]:)?\//i.test(folder) ? "" : prefix) + folder + "/" + path;
          replace(
            sample,
            /\.jsonl?$/i.test(path) ? button("引用这个文件", () => register(ctx, c, base), true) : null,
            previewBody(data, (row) => openDrawer({ title: "样本详情", body: code(row) })),
          );
        } catch (e) {
          replace(sample, failure(e));
        }
      }
      async function enter(path = "") {
        replace(browser, skeleton({ rows: 3 }));
        replace(sample);
        try {
          const data = await api.get("/api/datasets/" + keyPath(item.key) + "/files", {
            signal: ctrl.signal,
            query: { path, depth: 1, limit: 500 },
          });
          replace(
            browser,
            breadcrumb(data.path, enter),
            filesTable(data, { onEnter: enter, onPreview: show }),
          );
        } catch (e) {
          replace(browser, failure(e));
        }
      }
      if (item.available)
        enter(ctx.query.path || "").then(() => {
          if (ctx.query.file) show(ctx.query.file);
        });
      else replace(browser, "该目录在本机不可用。");
    }
    const legacy = !demo && !Array.isArray(catalog.registered);
    replace(
      body,
      legacy
        ? h("div", { class: "alert alert-warn", role: "status" },
            "当前后端只提供旧版清单。请启动新版控制台并启用 --allow-writes，再刷新本页导入数据。")
        : null,
      stats,
      panel({ title: tabsBox, actions: search, body: table }),
    );
    draw();
    const initial = items.find((x) => x.key === ctx.query.key);
    if (initial) browse(initial);
    else if (!demo && ctx.query.import === "1") register(ctx, c);
  } catch (e) {
    replace(body, failure(e), button("重新加载", ctx.refresh));
  }
  return root;
}
