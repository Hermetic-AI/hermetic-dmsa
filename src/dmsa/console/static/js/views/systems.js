import { controls } from "./system-health.js";
import { retrievalForm, auditPanel, profileSummary } from "./retrieval.js";
import { h, replace } from "../dom.js";
import { abortScope } from "../api.js";

import { panel } from "../components/panel.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/empty.js";
import { skeleton } from "../components/skeleton.js";
import { openDrawer } from "../components/drawer.js";
import { openDialog, closeDrawer } from "../components/drawer.js";
import { badge } from "../components/badge.js";
import { icon } from "../icons.js";
import { canJob, canWrite } from "../store.js";
import { errorMessage, localStatus, statusTone, systemList, systemName } from "./experiment-contracts.js";
import {
  resetHealth,
  health,
  markHealth,
  field,
  button,
  link,
  target,
  code,
  isPreviewMode,
  previewBanner,
  client,
  proxy,
} from "./experiment-contracts.js";

import { readDemoState, writeDemoState } from "./experiment-preview.js";
export const meta = {
  title: "记忆项目",
  group: "评测",
  icon: "memories",
  description: "配置并探测 DMSA、Mem0、Memobase 等适配器",
};
const DEFAULT_MAPPING = {
  ingest_body: { namespace: "{{namespace}}", turns: "{{turns}}" },
  search_body: {
    namespace: "{{namespace}}",
    query: "{{query}}",
    top_k: "{{params.top_k}}",
  },
  reset_body: { namespace: "{{namespace}}" },
  search_response_path: "$.memories",
};
const ENDPOINTS = ["ingest", "search", "reset"];
const bodyOr = (value, fallback) => {
  try {
    return value ? JSON.parse(value) : fallback;
  } catch {
    return null;
  }
};
const error = (e) =>
  h("div", { class: "alert alert-bad" }, errorMessage(e, "连接失败，请检查服务地址和鉴权环境变量。"));
function healthBadge(item) {
  return badge(localStatus(health(item)), { kind: statusTone(health(item)) });
}
function steps(payload) {
  return h(
    "div",
    { class: "stack" },
    ...(payload?.steps || []).map((s) =>
      h(
        "div",
        { class: "dry-run-step " + (s.ok ? "is-ok" : "is-bad") },
        h("strong", {}, s.ok ? "通过" : "失败"),
        h("span", { class: "mono" }, s.step),
        h("span", { class: "mono" }, Number.isFinite(s.elapsed_ms) ? s.elapsed_ms + " ms" : "—"),
        s.result ? h("pre", { class: "code xp-code" }, JSON.stringify(s.result, null, 2)) : null,
      ),
    ),
  );
}
export async function render(ctx) {
  const scope = abortScope(),
    root = h("div", { class: "stack" }),
    head = h("div", {}),
    body = h("div", { class: "stack" });
  const preview = isPreviewMode(ctx),
    signal = scope.signal,
    c = client(signal);
  root.append(head);
  if (preview) root.append(previewBanner(ctx, "/systems"));
  root.append(body, proxy());
  let systems = [],
    fileDefaults = null,
    fileParams = null,
    snapshotOnly = false,
    trialsAvailable = false,
    verificationAvailable = false,
    directAvailable = false,
    domainLayersAvailable = false,
    compiledRevisionAvailable = false,
    semanticRevisionAvailable = false,
    fieldRevisionAvailable = false,
    fieldSearchAvailable = false,
    conditionsAvailable = false,
    fileError = null;
  const live = preview ? null : controls(c, signal, () => systems);
  if (live) root.insertBefore(live.wrapper, body);
  const sharedProject = () =>
    systems.find(
      (x) => x.name === "DMSA 通用配置" && x.version === "dmsa.toml" && x.connection?.arm === "dmsa",
    );
  const openSwitches = () =>
    edit(
      sharedProject() ?? {
        name: "DMSA 通用配置",
        version: "dmsa.toml",
        connection: { arm: "dmsa" },
      },
    );
  const drawHead = () =>
    replace(
      head,
      h(
        "div",
        { class: "page-head" },
        h(
          "div",
          {},
          h("h1", {}, "记忆项目"),
          h("p", { class: "lede" }, "在 DMSA 项目右侧选择「功能开关」，可查看和修改当前项目的检索配置。"),
        ),
        h(
          "div",
          { class: "actions" },
          preview ? null : previewBanner(ctx, "/systems"),
          button("刷新", () => load()),
          !preview && (sharedProject() || fileDefaults) ? button("DMSA 功能开关", openSwitches) : null,
          h("button", { class: "btn btn-primary", onclick: () => edit() }, icon("plus"), "接入新项目"),
        ),
      ),
    );
  function edit(existing = null, auto = false) {
    const base = existing || {},
      knownHeaders = base.connection?.headers || {},
      initialEndpoint = base.connection?.base_url || "";
    const name = h("input", {
      class: "input",
      value: base.name || "",
      placeholder: "请为这套配置命名",
    });
    const version = h("input", {
      class: "input",
      value: base.version || "local",
    });
    const mode = h(
      "select",
      { class: "select" },
      h(
        "option",
        {
          value: "local_python",
          selected: base.adapter_type !== "http_custom",
        },
        "本地适配器",
      ),
      h("option", { value: "http_custom", selected: base.adapter_type === "http_custom" }, "HTTP 接口"),
    );
    const arm = h(
      "select",
      { class: "select" },
      ...["dmsa", "sparse", "no_memory", "mem0", "memobase"].map((x) =>
        h("option", { value: x, selected: base.connection?.arm === x }, x),
      ),
    );
    const url = h("input", {
      class: "input mono",
      value: initialEndpoint,
      placeholder: "http://127.0.0.1:18888",
    });
    const headers = Object.entries(knownHeaders).map(([k, v]) => ({
      name: k,
      value: String(v),
    }));
    const headersNode = h("div", { class: "stack xp-headers" }),
      endpointsNode = h("div", { class: "stack" });
    let map = structuredClone(
        Object.keys(base.payload_mapping || {}).length ? base.payload_mapping : DEFAULT_MAPPING,
      ),
      params = {
        top_k: 5,
        concurrency: 1,
        ingest_wait_ms: 500,
        ...base.default_params,
      };
    const mapping = h("textarea", { class: "input mono", rows: "8" }, JSON.stringify(map, null, 2));
    const topK = h("input", {
      class: "input",
      type: "number",
      required: true,
      min: 1,
      max: 1000,
      value: params.top_k,
    });
    const concurrency = h("input", {
      class: "input",
      type: "number",
      required: true,
      min: 1,
      max: 32,
      value: params.concurrency,
    });
    const wait = h("input", {
      class: "input",
      type: "number",
      required: true,
      min: 0,
      max: 60000,
      value: params.ingest_wait_ms,
    });
    const applyLimits = () => {
      if (base.id || base.default_params || !fileParams) return;
      const dmsa = mode.value === "local_python" && arm.value === "dmsa";
      topK.value = dmsa ? (fileParams.top_k ?? 5) : 5;
      concurrency.value = dmsa ? (fileParams.concurrency ?? 1) : 1;
    };
    mode.addEventListener("change", applyLimits);
    arm.addEventListener("change", applyLimits);
    applyLimits();
    const output = h("div", { class: "stack" });
    function drawHeaders() {
      replace(
        headersNode,
        h("strong", {}, "请求头"),
        ...headers.map((row, index) =>
          h(
            "div",
            { class: "row-tight" },
            h("input", {
              class: "input mono",
              value: row.name,
              oninput: (e) => (row.name = e.target.value),
              placeholder: "Header name",
            }),
            h("input", {
              class: "input mono",
              value: row.value,
              type: row.value === "***" ? "text" : "password",
              placeholder: row.value === "***" ? "已保存的引用，保留掩码即可" : "Bearer env:MEM0_API_KEY",
              oninput: (e) => (row.value = e.target.value),
            }),
            h(
              "button",
              {
                class: "btn btn-sm",
                onclick: () => {
                  headers.splice(index, 1);
                  drawHeaders();
                },
              },
              "删除",
            ),
          ),
        ),
        h(
          "button",
          {
            class: "btn btn-sm",
            onclick: () => {
              headers.push({ name: "Authorization", value: "" });
              drawHeaders();
            },
          },
          "添加请求头",
        ),
        h(
          "span",
          { class: "muted" },
          "鉴权引用使用 Bearer env:NAME。原地址保留 *** 表示沿用已有凭据，换地址需要填写新引用。",
        ),
      );
    }
    drawHeaders();
    const rows = {};
    for (const key of ENDPOINTS)
      rows[key] = {
        path: base.connection?.endpoints?.[key]?.path || "/" + key,
        method: base.connection?.endpoints?.[key]?.method || "POST",
      };
    const endpointGrid = h(
      "div",
      { class: "form-grid xp-endpoints" },
      ...ENDPOINTS.flatMap((key) => {
        let p = rows[key],
          inputPath = h("input", {
            class: "input mono",
            value: p.path,
            oninput: (e) => (p.path = e.target.value),
          }),
          method = h(
            "select",
            { class: "select" },
            ...["POST", "GET", "PUT", "PATCH", "DELETE"].map((x) =>
              h("option", { value: x, selected: p.method === x }, x),
            ),
          );
        method.addEventListener("change", () => (p.method = method.value));
        return [
          h("label", { class: "field" }, h("span", { class: "field-label" }, key + " 路径"), inputPath),
          h("label", { class: "field" }, h("span", { class: "field-label" }, key + " 方法"), method),
        ];
      }),
    );
    endpointsNode.appendChild(endpointGrid);
    const retrieval = retrievalForm(
      base,
      name,
      fileDefaults,
      snapshotOnly,
      trialsAvailable,
      verificationAvailable,
      directAvailable,
        conditionsAvailable,
        fieldSearchAvailable,
        fieldRevisionAvailable,
        semanticRevisionAvailable,
        compiledRevisionAvailable,
        domainLayersAvailable,
    );
    const updateRetrieval = () => {
      retrieval.node.hidden = mode.value !== "local_python" || arm.value !== "dmsa";
    };
    arm.addEventListener("change", updateRetrieval);
    mode.addEventListener("change", updateRetrieval);
    updateRetrieval();
    const collect = () => {
      const values = bodyOr(mapping.value, null);
      if (mode.value === "http_custom" && (!values || typeof values !== "object" || Array.isArray(values)))
        throw Error("映射需要合法的 JSON 对象。");
      const conn =
        mode.value === "local_python"
          ? { arm: arm.value, ...(arm.value === "dmsa" ? retrieval.collect() : {}) }
          : {
              base_url: url.value.trim(),
              headers: Object.fromEntries(headers.map((x) => [x.name.trim(), x.value.trim()])),
              endpoints: { ...base.connection?.endpoints, ...rows },
            };
      if (mode.value === "http_custom")
        for (const [k, v] of Object.entries(conn.headers))
          if (v === "***" && (initialEndpoint !== url.value.trim() || knownHeaders[k] !== "***"))
            throw Error("切换了服务地址，请重新填写鉴权环境变量。");
      if (mode.value === "http_custom") {
        for (const [k, v] of Object.entries(conn.headers)) {
          if (
            !k ||
            !v ||
            (/auth|token|key|secret|credential|password|cookie/i.test(k) &&
              v !== "***" &&
              !/^(Bearer )?env:[A-Za-z_]\w*$/.test(v))
          )
            throw Error("请使用 env:NAME 或 Bearer env:NAME 填写鉴权。");
          if (preview) conn.headers[k] = "***";
        }
        if (headers.length !== new Set(headers.map((x) => x.name.trim().toLowerCase())).size)
          throw Error("请求头名称不能重复。");
      }
      return {
        name: name.value.trim(),
        version: version.value.trim() || "local",
        adapter_type: mode.value,
        connection: conn,
        payload_mapping: mode.value === "http_custom" ? values : {},
        default_params: {
          ...params,
          ...(!base.id && !base.default_params && conn.arm === "dmsa" && fileParams?.timeout_sec
            ? { timeout_sec: fileParams.timeout_sec }
            : {}),
          top_k: Number(topK.value),
          concurrency: Number(concurrency.value),
          ingest_wait_ms: Number(wait.value),
        },
      };
    };
    const save = h("button", { class: "btn btn-primary", disabled: !preview && !canWrite() }, "保存配置");
    const test = h(
      "button",
      { class: "btn", disabled: !preview && (!canJob() || !canWrite()) },
      "测试连通性 (Dry-Run)",
    );
    const remove = h(
      "button",
      {
        class: "btn btn-ghost",
        onclick: () =>
          openDialog({
            title: "删除项目？",
            body: "历史实验将保留项目快照。",
            footer: (close) => [
              h("button", { class: "btn", onclick: close }, "返回"),
              h(
                "button",
                {
                  class: "btn btn-primary",
                  onclick: async (e) => {
                    e.target.disabled = true;
                    try {
                      if (preview) {
                        const state = readDemoState();
                        state.systems = state.systems.filter((x) => x.id !== base.id);
                        writeDemoState(state);
                      } else await c.remove(base.id);
                      close();
                      closeDrawer();
                      await load();
                    } catch (e) {
                      close();
                      replace(output, error(e));
                    }
                  },
                },
                "确认删除",
              ),
            ],
          }),
      },
      "删除",
    );
    let dirty = !base.id;
    const submit = async (testing) => {
      if (dirty && !preview && !canWrite()) return;
      test.disabled = save.disabled = remove.disabled = true;
      try {
        if (dirty) {
          const values = collect();
          if (fileError && !base.id && values.connection?.arm === "dmsa")
            throw Error("通用配置错误，请修正文件并刷新后再新建。");
          if (!values.name) throw Error("请填写项目名称。");
          for (const control of [topK, concurrency, wait]) if (!control.reportValidity()) return;
          if (values.adapter_type === "http_custom" && !/^https?:\/\//.test(values.connection.base_url))
            throw Error("请填写有效的 HTTP 服务地址。");
          replace(output, "正在保存…");
          let saved;
          if (preview) {
            const state = readDemoState();
            saved = {
              ...values,
              id: base.id || "preview-sys-" + Date.now(),
              demo: true,
              demo_health: "preview",
            };
            const index = state.systems.findIndex((item) => item.id === saved.id);
            if (index >= 0) state.systems[index] = saved;
            else state.systems.unshift(saved);
            writeDemoState(state);
          } else {
            saved = await c.save(base.id, values);
            if (values.connection.retrieval && !saved.connection?.retrieval)
              throw Error("当前服务版本不支持实验配置，请先重启控制台。");
          }
          resetHealth(saved.id);
          await load(false);
          if (testing) edit(saved, true);
          else closeDrawer();
        } else if (testing) await probe(base, output);
        else closeDrawer();
      } catch (e) {
        replace(output, error(e));
      } finally {
        test.disabled = !preview && (!canJob() || !canWrite());
        save.disabled = !preview && !canWrite();
        remove.disabled = false;
        const pane = output.closest(".drawer-body");
        if (pane) pane.scrollTop = pane.scrollHeight;
      }
    };
    save.onclick = () => submit(false);
    test.onclick = () => submit(true);
    const footer = () => [base.id && (preview || canWrite()) ? remove : null, test, save];
    const localFields = h(
      "label",
      { class: "field" },
      h("span", { class: "field-label" }, "本地评测分支"),
      arm,
    );
    const httpFields = h(
      "div",
      { class: "stack" },
      h("label", { class: "field" }, h("span", { class: "field-label" }, "服务地址"), url),
      headersNode,
      h("h3", {}, "端点配置"),
      endpointsNode,
      field("请求体与响应 JSONPath 映射", mapping, "每个请求都需要包含 {{namespace}}。"),
    );
    const body = h(
      "div",
      { class: "stack" },
      h(
        "div",
        { class: "form-grid" },
        h("label", { class: "field" }, h("span", { class: "field-label" }, "项目名称"), name),
        h("label", { class: "field" }, h("span", { class: "field-label" }, "版本"), version),
        h("label", { class: "field" }, h("span", { class: "field-label" }, "接入方式"), mode),
      ),
      localFields,
      retrieval.node,
      httpFields,
      h(
        "div",
        { class: "form-grid" },
        h("label", { class: "field" }, h("span", { class: "field-label" }, "默认 top_k"), topK),
        h("label", { class: "field" }, h("span", { class: "field-label" }, "默认并发"), concurrency),
        h("label", { class: "field" }, h("span", { class: "field-label" }, "写入等待 ms"), wait),
      ),
      output,
    );
    mode.addEventListener("change", () => {
      localFields.hidden = mode.value !== "local_python";
      httpFields.hidden = mode.value !== "http_custom";
    });
    localFields.hidden = mode.value !== "local_python";
    httpFields.hidden = mode.value !== "http_custom";
    body.addEventListener("input", () => {
      dirty = true;
      replace(output, "测试将先保存当前配置。");
    });
    headersNode.addEventListener("click", (e) => {
      if (e.target.tagName === "BUTTON") dirty = true;
    });
    replace(
      output,
      h(
        "p",
        { class: "muted" },
        preview
          ? "仅模拟写入、检索和清理，不连接实际服务。"
          : "测试前会先保存更改。测试通过后，本标签页内可以选择该项目。",
      ),
    );
    openDrawer({
      title: existing
        ? (base.connection?.arm === "dmsa" ? "功能开关 · " : "编辑 ") + systemName(base)
        : "接入新项目",
      subtitle: preview
        ? "交互预览 · 仅在当前标签页保存示例"
        : canWrite()
          ? base.connection?.arm === "dmsa"
            ? snapshotOnly && base.version === "dmsa.toml"
              ? "当前显示已保存的项目。修改 dmsa.toml 后运行 sync-switches.cmd，再刷新页面。网页保存不会改写文件。"
              : "保存只影响本项目，文件里的默认值保持不变。"
            : "原地址可保留已保存的鉴权引用。"
          : "当前只读，可查看表单，保存及测试未开放。",
      body,
      footer,
      width: 760,
    });
    if (auto) submit(true);
  }
  async function load(showSkeleton = true) {
    drawHead();
    if (showSkeleton) replace(body, skeleton({ rows: 6, height: 48 }));
    try {
      const response = preview ? null : await c.systems();
      systems = preview ? readDemoState().systems : systemList(response);
      fileError = response?.retrieval_error ?? null;
      fileParams = response?.parameter_defaults ?? sharedProject()?.default_params ?? null;
      directAvailable = preview || response?.direct_evidence === true;
      domainLayersAvailable = preview || response?.domain_layer_trials === true;
      compiledRevisionAvailable = preview || response?.compiled_revision_trials === true;
      semanticRevisionAvailable = preview || response?.semantic_revision_trials === true;
      fieldRevisionAvailable = preview || response?.field_revision_trials === true;
      fieldSearchAvailable = preview || response?.field_search_trials === true;
      conditionsAvailable = preview || response?.condition_trials === true;
      verificationAvailable = preview || response?.answer_verification === true;
      trialsAvailable = preview || response?.retrieval_trials === true;
      snapshotOnly = !preview && !fileError && !response?.retrieval_defaults;
      fileDefaults = fileError
        ? null
        : (response?.retrieval_defaults ?? sharedProject()?.connection?.retrieval ?? null);
      drawHead();
      live?.reset();
      replace(
        body,
        fileError
          ? h("div", { class: "alert alert-bad" }, "通用配置文件无效，请检查 dmsa.toml。" + fileError)
          : null,
        panel({
          title: "已接入项目",
          subtitle: preview
            ? "示例项目"
            : "轻检只查看服务和资源。完整测试会写入临时记忆、检索并尝试清理，可离开页面。",
          actions: link("发起对比评测", target(ctx, "/runs?new=1")),
          body: dataTable({
            dense: true,
            maxHeight: 580,
            rowKey: "id",
            columns: [
              {
                key: "name",
                label: "项目",
                render: (x) =>
                  h(
                    "div",
                    {},
                    h("strong", {}, systemName(x)),
                    profileSummary(x) ? h("div", { class: "dim" }, profileSummary(x)) : null,
                    h("span", { class: "mono dim" }, x.id),
                  ),
              },
              { key: "version", label: "版本" },
              {
                key: "adapter_type",
                label: "接入方式",
                render: (x) =>
                  badge(x.adapter_type === "local_python" ? "本地适配器" : "HTTP 接口", {
                    kind: "neutral",
                    dot: false,
                  }),
              },
              { key: "health", label: "连接与完整测试", render: live ? live.cell : healthBadge },
              {
                key: "default_params",
                label: "默认参数",
                render: (x) =>
                  h(
                    "span",
                    { class: "mono dim" },
                    "top_k " +
                      (x.default_params?.top_k ?? "—") +
                      " · 并发 " +
                      (x.default_params?.concurrency ?? "—") +
                      " · 等待 " +
                      (x.default_params?.ingest_wait_ms ?? "—") +
                      "ms",
                  ),
              },
              {
                key: "actions",
                label: "操作",
                className: "col-actions",
                render: (x) =>
                  h(
                    "div",
                    { class: "row-tight" },
                    x.connection?.arm === "dmsa"
                      ? h("button", { class: "btn btn-sm", onclick: () => edit(x) }, "功能开关")
                      : preview || canWrite()
                        ? h("button", { class: "btn btn-sm", onclick: () => edit(x) }, "编辑")
                        : null,
                    (preview || canWrite()) && x.connection?.arm === "dmsa"
                      ? h(
                          "button",
                          {
                            class: "btn btn-sm",
                            onclick: () => edit({ ...x, id: undefined, name: x.name + " 副本" }),
                          },
                          "复制",
                        )
                      : null,
                    preview || canJob()
                      ? h(
                          "button",
                          { class: "btn btn-sm", dataset: { check: x.id }, onclick: () => runProbe(x) },
                          "测试连接",
                        )
                      : null,
                  ),
              },
            ],
            rows: systems,
            empty: emptyState({
              title: "还未接入记忆项目",
              hint: "接入 DMSA、Mem0 或 Memobase，再做连通性检查。",
            }),
          }),
        }),
      );
      live?.paint();
      live?.monitor.tick();
    } catch (e) {
      replace(
        body,
        panel({ title: "项目列表暂不可用", subtitle: "仍可查看接入表单或使用差旅示例。", body: error(e) }),
      );
    }
  }
  async function runProbe(system) {
    const result = h("div", {}, "正在检测…");
    openDrawer({ title: system.name + " · Dry-Run", body: result });
    await probe(system, result);
  }
  async function probe(system, output) {
    if (preview) markHealth(system, false);
    else setTimeout(() => live.monitor.tick(), 400);
    replace(output, "正在后台测试写入、检索和清理，可离开页面…");
    try {
      const data = preview
        ? {
            ok: true,
            steps: ["Ingest", "Search", "Reset"].map((step, i) => ({
              step,
              ok: true,
              elapsed_ms: [31, 18, 9][i],
            })),
          }
        : await c.probe(system.id);
      if (preview) {
        system.demo_health = "preview_ready";
        writeDemoState(readDemoState());
      }
      if (preview) markHealth(system, data.ok);
      else system.health = { ready: data.ok, last: data };
      replace(
        output,
        preview ? "模拟探针 · 未连接服务" : null,
        healthBadge(system),
        data.error_message ? h("span", { class: "alert alert-bad" }, data.error_message) : null,
        steps(data),
        data.audit ? auditPanel(data.audit) : null,
        data.memories?.length
          ? h("div", { class: "stack" }, h("strong", {}, "召回记忆"), code(data.memories))
          : null,
      );
    } catch (e) {
      replace(output, error(e));
    }
    if (signal.aborted) return;
    if (live) await live.monitor.tick();
    else await load(false);
  }
  await load();
  if (!preview && !signal.aborted && ctx.query?.switches === "default" && (sharedProject() || fileDefaults))
    openSwitches();
  root.destroy = () => scope.abort();
  return root;
}
