import { h, replace } from "../dom.js";
import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { openDrawer } from "../components/drawer.js";
import { client, input, button, failure, code, textOf } from "./experiment-contracts.js";
import { samples } from "./experiment-preview.js";

export async function showSamples(box, ds, demo, parent) {
  const id = ds.id,
    c = client(parent);
  let local = demo ? ds.samples || samples(ds.total_cases).map(({ wrong, ...row }) => row) : null;
  const results = h("div"),
    notice = h("div"),
    status = h("span", { role: "status", class: "muted" }),
    more = h("div", { class: "actions" });
  let timer, request;
  const search = input("", {
    type: "search",
    placeholder: "搜索全部样本",
    "aria-label": "搜索全部样本",
    maxlength: 512,
    oninput() {
      request?.abort();
      clearTimeout(timer);
      status.textContent = "正在搜索…";
      replace(more);
      timer = setTimeout(refresh, 250);
    },
  });
  parent.addEventListener(
    "abort",
    () => {
      request?.abort();
      clearTimeout(timer);
    },
    { once: true },
  );

  // 静态页面可先于服务端更新。旧服务只提供短预览，明确标注范围。
  async function readPage(reader, offset, q, signal) {
    if (local) return localPage(local, q);
    try {
      return await reader.samples(id, offset, q);
    } catch (e) {
      if (e.status !== 404 || offset || signal.aborted) throw e;
      const preview = await reader.preview(id);
      if (!signal.aborted) {
        local = preview.items;
        search.placeholder = "搜索当前预览";
        search.setAttribute("aria-label", search.placeholder);
        replace(
          notice,
          h(
            "p",
            { class: "muted", role: "status" },
            "旧版服务只提供前 " +
              local.length +
              " 条预览。请重启控制台服务并刷新页面，即可浏览和搜索全部样本。",
          ),
        );
      }
      return localPage(preview.items, q);
    }
  }

  async function show(item) {
    const body = h("div", { class: "stack" }, "正在读取对话…");
    openDrawer({ title: item.case_id, subtitle: item.category, width: 620, body });
    try {
      const row = local ? local[item.position] : await c.sample(id, item.position);
      if (row.case_id !== item.case_id) throw Error("数据源已变化，请刷新列表。");
      replace(
        body,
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
                    (t?.role === "user" ? "用户" : t?.role || "记录") + " · " + textOf(t?.content ?? t),
                  ),
                )
              : code(session),
          ),
        ),
        h("details", {}, h("summary", {}, "标准样本 JSON"), code(row)),
      );
    } catch (e) {
      replace(body, failure(e));
    }
  }

  function renderRows(rows) {
    return dataTable({
      rows,
      onRowClick: show,
      maxHeight: "60vh",
      columns: [
        { key: "position", label: "序号", align: "right", render: (x) => x.position + 1 },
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
    });
  }

  async function refresh() {
    request?.abort();
    request = new AbortController();
    const signal = request.signal,
      q = search.value.trim();
    const reader = client(signal);
    let offset = 0,
      busy = false,
      table,
      done = false;
    replace(results);
    replace(more);
    status.textContent = q ? "正在搜索…" : "正在读取样本…";
    async function load() {
      if (busy || done || signal.aborted) return;
      busy = true;
      if (offset) replace(more, "正在加载更多样本…");
      try {
        const { items, total, matched } = await readPage(reader, offset, q, signal);
        if (signal.aborted) return;
        if (!items.length && offset < matched) throw Error("数据源已变化，请刷新列表。");
        if (!offset) {
          table = renderRows(items);
          table.addEventListener("scroll", () => {
            if (table.scrollTop + table.clientHeight >= table.scrollHeight - 240) load();
          });
          replace(
            results,
            matched
              ? table
              : h("p", { class: "muted" }, q ? "没有匹配的样本，换个关键词试试。" : "暂无样本。"),
          );
        } else {
          const batch = renderRows(items);
          table.querySelector("tbody").append(...batch.querySelector("tbody").rows);
        }
        offset += items.length;
        done = offset >= matched;
        status.textContent =
          (local && !demo ? "预览 " : "共 ") +
          total +
          " 条" +
          (q ? " · 匹配 " + matched + " 条" : "") +
          (done ? "" : " · 已显示 " + offset + " 条");
        replace(more, done ? null : button("加载更多", load));
      } catch (e) {
        if (signal.aborted) return;
        status.textContent = "读取失败";
        const error = e.status === 404 ? Error("当前控制台服务版本较旧，请重启服务后刷新页面。") : e;
        replace(more, failure(error), button("重试", refresh));
      } finally {
        busy = false;
      }
    }
    await load();
  }

  replace(
    box,
    panel({
      title: "标准化样本",
      subtitle: "可搜索样本 ID、类别、问题、参考答案和对话内容。点击任意一行查看完整对话。",
      actions: [status, search],
      body: [notice, results, more],
      foot: h("details", {}, h("summary", {}, "字段映射"), code(ds.field_mapping || {})),
    }),
  );
  await refresh();
}

function localPage(rows, query) {
  const q = query.toLowerCase();
  const matches = (value) =>
    value && typeof value === "object"
      ? Object.values(value).some(matches)
      : String(value).toLowerCase().includes(q);
  const items = rows
    .map((row, position) => ({ ...row, position }))
    .filter((x) => !q || [x.case_id, x.category, x.query, x.ground_truth, x.sessions].some(matches));
  return { items, total: rows.length, matched: items.length };
}
