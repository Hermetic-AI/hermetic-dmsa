import { auditPanel } from "./retrieval.js";
import { h, replace } from "../dom.js";
import { getToken } from "../api.js";
import { panel, stat } from "../components/panel.js";
import { meter } from "../components/meter.js";
import { canJob } from "../store.js";
import { readDemoState, writeDemoState, demoSamples } from "./experiment-preview.js";
import {
  head,
  button,
  link,
  input,
  proxy,
  client,
  experimentPath,
  runSystemName,
  active,
  utc,
  localStatus,
  stateBadge,
  failure,
  option,
  isPreviewMode,
  previewBanner,
  target,
} from "./experiment-contracts.js";

export async function render(ctx) {
  const ctrl = new AbortController(),
    c = client(ctrl.signal),
    id = ctx.params.experimentId,
    demo = isPreviewMode(ctx);
  const root = h("div", { class: "stack" }),
    notice = h("div"),
    summary = h("div", { class: "xp-stats" }),
    cards = h("div", { class: "xp-run-grid" });
  const terminal = h("div", { class: "xp-terminal", role: "log" }),
    counter = h("span", { class: "muted" });
  const events = [],
    times = new Map(),
    seen = new Set();
  let exp,
    source,
    timer,
    tick,
    frame,
    busy = false;
  const cancel = button("取消实验", () => act("cancel"));
  const retry = button("仅重试失败项", () => act("retry-failed"));
  const project = h(
    "select",
    { class: "select", "aria-label": "日志项目", onchange: logs },
    option("", "全部项目"),
  );
  const level = h(
    "select",
    { class: "select", "aria-label": "日志级别", onchange: logs },
    option("", "全部级别"),
    option("info", "信息"),
    option("warn", "警告"),
    option("error", "错误"),
  );
  const caseFilter = input("", {
    type: "search",
    placeholder: "筛选样本 ID",
    "aria-label": "筛选样本 ID",
    oninput: logs,
  });
  const auto = h("input", { type: "checkbox", checked: true, onchange: logs });
  const download = button("下载日志", () => {
    const url = URL.createObjectURL(
      new Blob([events.map((x) => JSON.stringify(x)).join("\n")], { type: "application/x-ndjson" }),
    );
    h("a", { href: url, download: id + ".jsonl" }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  const allowed = demo || canJob();
  function logs() {
    const top = terminal.scrollTop;
    const query = caseFilter.value.trim().toLowerCase();
    const visible = events.filter(
      (e) =>
        (!query ||
          String(e.case_id ?? "")
            .toLowerCase()
            .includes(query)) &&
        (!project.value || project.value === e.run_id) &&
        (!level.value || level.value === e.level),
    );
    const lines = visible
      .slice(-400)
      .map((e) =>
        h(
          "div",
          { class: "xp-logline xp-" + e.level },
          h(
            "time",
            { class: "xp-logtime" },
            Number.isFinite(utc(e.timestamp)) ? new Date(utc(e.timestamp)).toLocaleTimeString("en-GB") : "—",
          ),
          e.level.toUpperCase(),
          h("span", { class: "xp-logproject" }, e.project),
          h("span", { class: "xp-logmsg" }, [e.case_id, e.message].filter(Boolean).join(" · ")),
        ),
      );
    replace(terminal, lines.length ? lines : events.length ? "当前筛选下没有事件" : "等待实验事件…");
    counter.textContent =
      visible.length +
      " 条匹配 · 共 " +
      events.length +
      " 条" +
      (visible.length > 400 ? " · 显示最新 400 条" : "");
    terminal.scrollTop = auto.checked ? terminal.scrollHeight : top;
    download.disabled = !events.length;
  }
  function paint() {
    const runs = exp.runs || [];
    const failed = runs.reduce((sum, r) => sum + r.progress.failed, 0);
    cancel.disabled = busy || !allowed || !active(exp.status);
    retry.disabled = busy || !allowed || active(exp.status) || !failed;
    replace(
      summary,
      stat({ label: "实验状态", value: localStatus(exp.status) }),
      stat({ label: "参与项目", value: runs.length }),
      stat({ label: "已完成", value: runs.reduce((sum, r) => sum + r.progress.completed, 0) }),
      stat({ label: "失败", value: failed }),
    );
    replace(
      cards,
      runs.map((r) => {
        const { failed, completed, total } = r.progress,
          clock = times.get(r.id);
        const elapsed = r.elapsed_ms ?? (clock?.end ?? (active(r.status) ? Date.now() : NaN)) - clock?.start;
        return h(
          "article",
          { class: "xp-run-card" },
          h("div", { class: "xp-run-title" }, h("strong", {}, runSystemName(r)), stateBadge(r.status)),
          h(
            "details",
            {},
            h("summary", {}, "冻结配置与模型版本"),
            h(
              "pre",
              { class: "code xp-code" },
              JSON.stringify(
                {
                  requested: r.system_snapshot?.connection?.retrieval || "旧版或其他系统",
                  models: r.system_snapshot?.execution_models ?? "未记录",
                  answer_digest: r.system_snapshot?.answer_digest,
                  implementation: r.system_snapshot?.implementation,
                  evaluation: r.system_snapshot?.evaluation ?? "历史未知",
                },
                null,
                2,
              ),
            ),
          ),
          h(
            "div",
            { class: "xp-run-metrics" },
            stat({ label: "成功", value: completed }),
            stat({ label: "失败", value: failed }),
            stat({
              label: "耗时",
              value: Number.isFinite(elapsed) ? (Math.max(0, elapsed) / 1000).toFixed(1) + " s" : "—",
            }),
          ),
          meter(total ? (completed + failed) / total : 0, {
            label: completed + failed + " / " + total,
            kind: failed ? "warn" : "ok",
            showValue: true,
          }),
        );
      }),
    );
  }
  function push(data, seq) {
    if (seq && seen.has(seq)) return;
    if (seq) seen.add(seq);
    const run = exp.runs.find((r) => r.id === data.run_id);
    if (run) {
      const time = utc(data.timestamp);
      if (Number.isFinite(time)) {
        const clock = times.get(run.id) || { start: time };
        if (data.type === "done") clock.end = time;
        times.set(run.id, clock);
      }
      if (active(exp.status) && data.progress) {
        run.progress = data.progress;
        run.status = data.status || run.status;
      }
    }
    const level =
      data.case_status === "failed" || ["failed", "partial_failed"].includes(data.status)
        ? "error"
        : (data.level || "info").toLowerCase();
    const message = /whitelist|allowlist|argv|manifest|--allow-|白名单/i.test(data.message)
      ? "执行条件未满足，请检查当前配置。"
      : data.message || data.type;
    events.push({ ...data, level, message, project: run ? runSystemName(run) : "实验" });
    if (!frame)
      frame = requestAnimationFrame(() => {
        frame = 0;
        paint();
        logs();
      });
  }
  function stop() {
    source?.close();
    clearInterval(timer);
    clearInterval(tick);
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
  }
  root.destroy = () => {
    ctrl.abort();
    stop();
  };
  async function refresh() {
    if (busy || ctrl.signal.aborted) return;
    try {
      exp = await c.detail(id);
      paint();
      if (!active(exp.status)) {
        clearInterval(timer);
        if (source?.readyState !== 1) source?.close();
      }
    } catch (e) {
      replace(notice, failure(e));
    }
  }
  function simulate() {
    const rows = demoSamples(exp);
    for (const r of exp.runs)
      push({ run_id: r.id, timestamp: exp.created_at, message: "Ingest · 已加载差旅记录" });
    if (!active(exp.status)) {
      for (const r of exp.runs)
        for (const row of rows.slice(0, r.progress.completed))
          push({
            run_id: r.id,
            case_id: row.case_id,
            timestamp: exp.created_at,
            message: "Search · 模拟检索完成",
          });
      for (const r of exp.runs)
        push({
          run_id: r.id,
          timestamp: exp.created_at,
          message: "Search → Reset · " + localStatus(r.status),
        });
      return;
    }
    const started = Date.now();
    tick = setInterval(() => {
      for (const r of exp.runs) {
        const p = r.progress;
        if (!active(r.status)) continue;
        p.completed = Math.min(p.total, p.completed + Math.ceil(p.total / 16));
        r.elapsed_ms = Date.now() - started;
        if (p.completed >= p.total) r.status = "completed";
        push({
          run_id: r.id,
          case_id: rows[p.completed - 1]?.case_id,
          timestamp: new Date().toISOString(),
          message:
            r.status === "completed" ? "Reset · 模拟完成" : "Search · " + p.completed + " / " + p.total,
        });
      }
      if (exp.runs.every((r) => !active(r.status))) {
        exp.status = "completed";
        clearInterval(tick);
      }
      writeDemoState(readDemoState());
    }, 600);
  }
  function connect() {
    stop();
    if (demo) {
      simulate();
      return;
    }
    if (active(exp.status)) timer = setInterval(refresh, 3000);
    if (!window.EventSource || !exp.id) return;
    if (getToken() && ctx.store?.get().capabilities.token_required) {
      replace(notice, "当前连接使用令牌，进度每 3 秒刷新。");
      return;
    }
    source = new EventSource(experimentPath(id) + "/stream");
    source.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data);
        push(data, e.lastEventId);
        if (data.type === "done" && active(exp.status)) refresh();
      } catch {
        replace(notice, "无法解析日志事件。");
      }
    };
    source.onerror = () => {
      if (!active(exp.status)) source.close();
      else replace(notice, "日志连接中断，正在重连…");
    };
    source.onopen = () => replace(notice);
  }
  async function act(action) {
    if (busy || !allowed) return;
    busy = true;
    paint();
    replace(notice, "正在提交…");
    try {
      if (demo) {
        stop();
        exp.status = action === "cancel" ? "cancelled" : "running";
        exp.runs.forEach((r) => {
          if (action === "cancel" && active(r.status)) r.status = "cancelled";
          if (action !== "cancel" && r.progress.failed) {
            r.status = "running";
            r.progress.failed = 0;
          }
        });
        writeDemoState(readDemoState());
      } else exp = await c.action(id, action);
      replace(notice);
      connect();
    } catch (e) {
      replace(
        notice,
        action === "cancel" && [404, 405].includes(e.status) ? "此版本暂不支持取消实验。" : failure(e),
      );
    } finally {
      busy = false;
      paint();
    }
  }
  try {
    exp = demo ? readDemoState().experiments.find((x) => x.id === id) : await c.detail(id);
    if (!exp?.id || ctrl.signal.aborted) throw Error("实验不存在。");
    for (const run of exp.runs) project.append(option(run.id, runSystemName(run)));
    const sample = h("div", { class: "stack" });
    let position = 0;
    async function inspect(offset) {
      try {
        const data = await c.cases(id, { limit: 1, offset });
        const item = data.items[0];
        if (!item) return;
        position = offset;
        replace(
          sample,
          h(
            "div",
            { class: "xp-controls" },
            button("上一题", () => inspect(position - 1), false, { disabled: position === 0 }),
            h("strong", {}, item.case_id + " · " + (offset + 1) + " / " + data.total),
            button("下一题", () => inspect(position + 1), false, { disabled: position + 1 >= data.total }),
          ),
          h("p", {}, item.query),
          h(
            "div",
            { class: "xp-run-grid" },
            item.results.map((r) =>
              h(
                "article",
                { class: "xp-run-card" },
                h(
                  "strong",
                  {},
                  runSystemName(exp.runs.find((x) => x.system_id === r.system_id)) +
                    " · " +
                    localStatus(r.status),
                ),
                auditPanel(r.audit, r),
              ),
            ),
          ),
        );
      } catch (e) {
        replace(sample, failure(e));
      }
    }
    const actions = h(
      "div",
      { class: "xp-controls" },
      project,
      level,
      caseFilter,
      h("label", { class: "xp-autoscroll" }, auto, "自动滚屏"),
      download,
    );
    root.append(
      head(
        exp.name,
        (exp.dataset_name || exp.dataset_id) + " / " + exp.split_name,
        link("实验列表", target(ctx, "/runs")),
        cancel,
        retry,
        button(
          "查看对比报告",
          () => ctx.navigate(target(ctx, "/runs/" + encodeURIComponent(id) + "/compare")),
          true,
        ),
      ),
    );
    if (demo) root.append(previewBanner(ctx, "/runs"));
    root.append(
      summary,
      notice,
      cards,
      demo
        ? null
        : panel({
            title: "逐题执行记录",
            subtitle: "已处理候选只说明实际调用。可在对比报告中核对交付顺序和得分。",
            actions: button("查看本题执行记录", () => inspect(position)),
            body: sample,
          }),
      panel({ title: "实时日志", actions, body: terminal, foot: counter }),
      proxy(),
    );

    paint();
    logs();
    connect();
  } catch (e) {
    replace(root, link("返回实验", target(ctx, "/runs")), failure(e), proxy());
  }
  return root;
}
