// 记忆图谱视图：有界关系子图、节点图例、计数与节点详情抽屉。

import { h, replace } from "../dom.js";
import { api, abortScope, describeError } from "../api.js";
import { num, truncate } from "../format.js";
import { panel, kv, sectionTitle } from "../components/panel.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { openDrawer } from "../components/drawer.js";
import { jsonView } from "../components/json.js";
import { forceGraph } from "../charts/force-graph.js";
import { seriesColor } from "../charts/chart-core.js";
import { nodeSearch } from "./graph-search.js";
import { icon } from "../icons.js";

export const meta = { title: "记忆图谱", group: "记忆", description: "代码锚点、工程关系与血缘的有界子图" };

const KIND_LABELS = { chunk: "切片", symbol: "符号", file: "文件", test: "测试" };
const DEPTHS = [1, 2, 3];
const MAX_LIMIT = 300;
const CHUNK_PREFIX = "chunk:";
const HINT = "拖拽空白处平移 · 滚轮缩放 · 拖拽节点移动 · 悬停高亮邻居 · 点击节点查看详情";

/**
 * 视图被替换时释放资源：同时提供三种触发方式。
 * 1. 根元素上的 destroy() 钩子（路由在替换前调用）；
 * 2. window 上的 console:dispose 事件（路由广播）；
 * 3. MutationObserver 兜底：根元素被直接移除时仍然释放。
 */
function watchDispose(root, dispose) {
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    window.removeEventListener("console:dispose", finish);
    observer.disconnect();
    dispose();
  };
  const observer = new MutationObserver(() => {
    if (!root.isConnected) finish();
  });
  observer.observe(document.body, { childList: true, subtree: true });
  window.addEventListener("console:dispose", finish);
  root.destroy = finish;
  return finish;
}

function legend(nodes) {
  const counts = new Map();
  nodes.forEach((node) => counts.set(node.kind, (counts.get(node.kind) || 0) + 1));
  return h(
    "div",
    { class: "chart-legend" },
    Array.from(counts.entries()).map(([kind, count], index) =>
      h("span", {}, h("span", { class: "swatch", style: { background: seriesColor(index) } }), `${KIND_LABELS[kind] || kind} · ${num(count)}`),
    ),
  );
}

export async function render(ctx) {
  const scope = abortScope();
  const state = { scope: "", root: "", depth: 1, limit: 120 };
  let scopes = [];
  let facetError = "";
  let inputs = {};
  let graph = null;

  const root = h("div", { class: "stack" });
  const head = h("div", { class: "page-head" });
  const controlPanel = h("div", {});
  const canvasWrap = h("div", { class: "stack" });
  const legendWrap = h("div", {});
  const sideBody = h("div", { class: "panel-body" });
  const bento = h("div", { class: "bento" });
  root.append(head, controlPanel, bento);
  bento.append(
    panel({ span: 8, title: "关系子图", subtitle: "节点、边与单节点度数都有硬上限，超出部分按权重截断", body: [canvasWrap, legendWrap] }),
    panel({ span: 4, title: "计数与参数", subtitle: "counts 与 truncated 均由后端给出", body: sideBody }),
  );

  replace(controlPanel, skeleton({ rows: 3, height: 28 }));
  try {
    scopes = (await api.get("/api/facets", { signal: scope.signal })).scope_counts || [];
  } catch (error) {
    facetError = describeError(error);
  }

  const disposeGraph = () => {
    if (graph) {
      graph.destroy();
      graph = null;
    }
  };

  const field = (id, label, node) => {
    inputs[id] = node;
    return h("div", { class: "field" }, h("label", { class: "field-label", for: id }, label), node);
  };

  const readControls = () => {
    state.scope = inputs["g-scope"].value;
    state.root = inputs["g-root"].value.trim();
    state.depth = Number(inputs["g-depth"].value) || 1;
    state.limit = Math.min(MAX_LIMIT, Math.max(1, Number(inputs["g-limit"].value) || 120));
  };

  const drawControls = () => {
    inputs = {};
    replace(
      controlPanel,
      panel({
        span: 12,
        title: "子图范围",
        subtitle: "scope 为空表示全库；root 指定起点切片，depth 为 1 到 3 的扩展跳数",
        body: [
          h(
            "div",
            { class: "form-grid" },
            field(
              "g-scope",
              "scope",
              h(
                "select",
                { class: "select", id: "g-scope" },
                h("option", { value: "", selected: state.scope === "" }, "全库"),
                scopes.map((item) => h("option", { value: item.name, selected: item.name === state.scope }, `${item.name} · ${num(item.count)}`)),
              ),
            ),
            field("g-root", "root 切片 ID", h("input", { class: "input", id: "g-root", value: state.root, placeholder: "留空则取最近切片" })),
            field("g-depth", "depth", h("select", { class: "select", id: "g-depth" }, DEPTHS.map((value) => h("option", { value, selected: value === state.depth }, `${value} 跳`)))),
            field("g-limit", "limit", h("input", { class: "input", id: "g-limit", type: "number", min: 1, max: MAX_LIMIT, value: state.limit })),
          ),
          h("div", { class: "row" }, h("button", { class: "btn btn-primary", onclick: () => load() }, icon("search", { size: 15 }), "生成子图")),
          facetError ? h("div", { class: "alert alert-bad" }, h("div", {}, facetError)) : null,
        ],
      }),
    );
  };

  const openNode = async (selected, nodes) => {
    const node = typeof selected === "string" ? nodes.find((item) => item.id === selected) : selected;
    if (!node) return;
    const chunkId = String(node.id).startsWith(CHUNK_PREFIX) ? String(node.id).slice(CHUNK_PREFIX.length) : "";
    openDrawer({ title: KIND_LABELS[node.kind] || node.kind || "节点", subtitle: node.id, body: skeleton({ rows: 5, height: 18 }) });
    let detail = null;
    let failure = "";
    if (chunkId) {
      try {
        detail = await api.get(`/api/memories/${encodeURIComponent(chunkId)}`, { signal: scope.signal });
      } catch (error) {
        failure = describeError(error);
      }
    }
    openDrawer({
      title: KIND_LABELS[node.kind] || node.kind || "节点",
      subtitle: node.id,
      body: h(
        "div",
        { class: "stack" },
        kv([
          ["节点 ID", h("span", { class: "mono" }, node.id)],
          ["种类", KIND_LABELS[node.kind] || node.kind || "—"],
          ["标签", truncate(node.label, 160)],
          ["scope", node.scope || "—"],
          ["度数", num(node.degree)],
        ]),
        failure ? h("div", { class: "alert alert-bad" }, h("div", {}, failure)) : null,
        detail
          ? h(
              "div",
              { class: "stack" },
              sectionTitle("切片正文"),
              h("pre", { class: "code" }, detail.text),
              kv([
                ["请求 / 会话", `${detail.request_id} / ${detail.session_id}`],
                ["角色 / 结果", `${detail.role} / ${detail.outcome}`],
                ["revision", detail.revision ?? "—"],
              ]),
            )
          : null,
        sectionTitle("原始节点"),
        jsonView(node, { maxHeight: 320 }),
      ),
      footer: (close) =>
        [
          detail ? h("a", { class: "btn", href: `#/memories/${encodeURIComponent(chunkId)}` }, "在记忆浏览中打开") : null,
          h("button", { class: "btn btn-primary", onclick: close }, "关闭"),
        ].filter(Boolean),
    });
  };

  const graphToolbar = (nodes) =>
    h(
      "div",
      { class: "row" },
      nodeSearch({ nodes, onPick: (node) => graph?.focusNode(node.id) }),
      h("span", { class: "push" }),
      h("button", { class: "btn btn-sm", type: "button", title: "放大", onclick: () => graph?.zoomIn() }, icon("plus", { size: 14 }), "放大"),
      h("button", { class: "btn btn-sm", type: "button", title: "缩小", onclick: () => graph?.zoomOut() }, "缩小"),
      h("button", { class: "btn btn-sm btn-ghost", type: "button", title: "复位平移与缩放", onclick: () => graph?.resetView() }, icon("target", { size: 14 }), "重置视图"),
    );

  const drawGraph = (payload) => {
    disposeGraph();
    const nodes = payload.nodes || [];
    const edges = payload.edges || [];
    if (!nodes.length) {
      replace(canvasWrap, emptyState({ title: "没有可展示的子图", hint: "该范围还没有代码锚点、工程关系或血缘边。" }));
      replace(legendWrap);
      return;
    }
    graph = forceGraph({ nodes, edges, height: 520, maxNodes: state.limit, onSelect: (selected) => openNode(selected, nodes) });
    replace(
      canvasWrap,
      graphToolbar(nodes),
      h("div", { class: "force-graph" }, graph.element, h("div", { class: "fg-hint" }, HINT)),
    );
    replace(legendWrap, legend(nodes));
  };

  const drawSide = (payload) => {
    const counts = payload.counts || {};
    replace(
      sideBody,
      payload.truncated
        ? h("div", { class: "alert alert-warn" }, h("div", {}, "子图已截断：部分节点或边超出上限被丢弃，可调大 limit 或缩小 scope。"))
        : h("div", { class: "alert alert-ok" }, h("div", {}, "子图完整：没有被截断的节点或边。")),
      kv([
        ["节点", num(counts.nodes)],
        ["边", num(counts.edges)],
        ["切片", num(counts.chunks)],
        ["锚点目标", num(counts.targets)],
        ["血缘边", num(counts.lineage)],
      ]),
      sectionTitle("请求参数"),
      kv([
        ["scope", state.scope || "全库"],
        ["root", state.root || "最近切片"],
        ["depth", state.depth],
        ["limit", state.limit],
      ]),
    );
  };

  const load = async () => {
    readControls();
    disposeGraph();
    replace(canvasWrap, skeleton({ rows: 6, height: 44 }));
    replace(legendWrap);
    replace(sideBody, skeleton({ rows: 4, height: 20 }));
    try {
      const payload = await api.get("/api/graph", {
        query: { scope: state.scope, root: state.root, depth: state.depth, limit: state.limit },
        signal: scope.signal,
      });
      drawGraph(payload);
      drawSide(payload);
    } catch (error) {
      replace(canvasWrap, h("div", { class: "alert alert-bad" }, h("div", {}, describeError(error))));
      replace(sideBody, emptyState({ title: "暂无计数", hint: "子图加载失败。" }));
    }
  };

  replace(head,
    h("div", {}, h("h1", {}, "记忆图谱"), h("p", { class: "lede" }, "代码锚点、工程关系与记忆血缘的有界视图：切片是节点，锚点与关系目标是另一类节点。")),
    h("div", { class: "actions" }, h("button", { class: "btn", onclick: () => ctx.refresh() }, icon("refresh", { size: 15 }), "刷新")));

  drawControls();
  await load();
  watchDispose(root, () => {
    disposeGraph();
    scope.abort();
  });
  return root;
}
