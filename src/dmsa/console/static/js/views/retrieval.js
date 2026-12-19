import { h } from "../dom.js";
import { field, option, code } from "./experiment-contracts.js";

const names = {
  scope_revision: "条件化局部更新",
  support_state: "失效传播",
  recheck: "主动补查",
  evidence_sets: "多证据组合",
  source_span: "原文定位",
};
const selects = {
  semantic_conditions: ["01.1 语义条件提取", {off:"关闭", scan:"扫描与绑定 · 仅记录"}],
  adaptive_schema: ["01.2 领域自适应条件表示", {off:"关闭", shadow:"仅提名", rank:"候选字段排序 · 实验", aware:"P0 条件感知排序", recall:"P0 + P1 领域字段召回", revision:"P0 + P1 + P2 条件修订", semantic:"P0 + P1 + P3 语义条件与修订意图", compiled:"P3.2 条件表达式编译", verified:"P3.2 + P3.3 修订关系验证", domain:"P3.4 领域自适应条件编译器", layers:"P3.4 + P3.5 多层条件覆盖关系图"}],
  domain_revision: ["01.3 跨场景记忆修订", {off:"关闭", proposal:"修订提案 · 不提交"}],
  extraction: [
    "记忆抽取",
    {
      raw: "B · 原始对话",
      rules: "C · 原文和规则",
      llm: "D · 原文和大模型",
      cascade: "E · 规则优先，模型辅助",
      none: "A · 无记忆",
      oracle: "F · 人工证据上界（仅诊断）",
    },
  ],
  lexical: [
    "中文分词",
    {
      cjk23: "双字 + 三字 · 实验",
      legacy: "原始分词",
      "cjk23-protect": "双字 + 三字 + 编号保护",
      "cjk23-joint": "编号保护 + 词面分组 + 时间排序",
    },
  ],
  embedding: [
    "Embedding",
    {
      off: "关闭",
      "qwen3-onnx": "Qwen3 0.6B · 本机 ONNX",
      "nomic-prefix": "Nomic · 区分查询与文档",
      nomic: "Nomic · 无前缀",
      "qwen3-06b": "Qwen3 0.6B · Ollama",
    },
  ],
  fusion: ["混合检索", { off: "关闭", weighted_rrf: "加权 RRF · 词面与向量" }],
  reranker: [
    "Reranker",
    {
      off: "关闭",
      "qwen3-8b": "Qwen3 8B · 交付后精排",
      "qwen3-8b-direct": "Qwen3 8B · 同义检索与原句直答",
      "qwen3-8b-check": "Qwen3 8B · 答题前证据核验",
      "qwen3-8b-pre": "Qwen3 8B · 装包前条件精排（12 组）",
    },
  ],
  rsi: ["RSI", { off: "关闭", shadow: "独立实验 · 仅记录，不发布" }],
};
const presets = {
  "DMSA 原始基线": [0, "legacy"],
  "DMSA 核心创新版": [2, "cjk23"],
  "DMSA 全部创新版": [5, "cjk23"],
  "DMSA 向量增强版": [2, "legacy", "qwen3-onnx"],
  "DMSA 混合检索版": [2, "cjk23", "qwen3-onnx", "weighted_rrf"],
  "DMSA 原句直答实验": [2, "cjk23-joint", "qwen3-onnx", "weighted_rrf", "qwen3-8b-direct"],
  "DMSA 证据核验实验": [2, "cjk23-joint", "qwen3-onnx", "weighted_rrf", "qwen3-8b-check"],
  "DMSA 检索优化实验": [2, "cjk23-joint", "qwen3-onnx", "weighted_rrf"],
  "DMSA 完整候选版": [5, "cjk23", "qwen3-onnx", "weighted_rrf", "qwen3-8b", "cascade"],
};
const labels = {
  recall: "证据召回",
  current: "有效记忆采用",
  answer: "回答正确",
  avoid_stale: "避免误用失效值",
};
const children = ["semantic_conditions", "adaptive_schema", "domain_revision"];
const choose = (items) =>
  h(
    "select",
    { class: "select" },
    Object.entries(items).map(([k, v]) => option(k, v)),
  );

export function profileSummary(system) {
  const r = system.connection?.retrieval;
  if (!r) return system.connection?.arm === "dmsa" ? "旧版 · 沿用运行环境" : "";
  if (["none", "oracle"].includes(r.extraction)) return selects.extraction[1][r.extraction];
  const active = Object.entries(names).filter(([key]) => r.features[key]).length;
  const source =
    r.embedding === "off"
      ? r.lexical.startsWith("cjk23")
        ? "双字 + 三字"
        : "原始分词"
      : r.embedding + (r.fusion === "off" ? " · 向量" : " · 混合");
  return [
    active + "/5 已开启",
    ...children.filter(k => r[k] && r[k] !== "off").map(k => selects[k][0] + " " + selects[k][1][r[k]]),
    source,
    selects.extraction[1][r.extraction],
    r.lexical.startsWith("cjk23-") ? selects.lexical[1][r.lexical] : "",
    r.reranker !== "off" ? selects.reranker[1][r.reranker] : "",
    r.rsi !== "off" ? "RSI 独立实验" : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

export function retrievalForm(
  base,
  name,
  defaults = null,
  snapshotOnly = false,
  trialsAvailable = true,
  verificationAvailable = true,
  directAvailable = true,
  conditionsAvailable = true,
  fieldSearchAvailable = true,
  fieldRevisionAvailable = true,
  semanticRevisionAvailable = true,
  compiledRevisionAvailable = true,
  domainLayersAvailable = true,
) {
  const initial = base.connection?.retrieval;
  const legacy = base.id && base.connection?.arm === "dmsa" && !initial;
  const preset = choose({
    ...(legacy && { legacy: "沿用旧项目配置" }),
    ...(defaults && { file: snapshotOnly ? "通用配置 · 已保存的项目" : "通用配置文件 · dmsa.toml" }),
    custom: "自定义",
    ...Object.fromEntries(Object.keys(presets).map((k) => [k, k])),
  });
  const switches = {},
    values = {};
  const grid = h("div", { class: "form-grid" });
  for (const [key, label] of Object.entries(names)) {
    switches[key] = choose({ 0: "关闭", 1: "开启", 2: "档位 2" });
    grid.append(field(label, switches[key]));
    if (key === "scope_revision") {
      for (const k of children) {
        values[k] = choose(selects[k][1]);
        grid.append(field(selects[k][0], values[k]));
      }
    }
  }
  for (const [key, [title, items]] of Object.entries(selects)) {
    if (children.includes(key)) continue;
    values[key] = choose(items);
    grid.append(field(title, values[key]));
  }
  if (!domainLayersAvailable) {
    for (const option of values.adaptive_schema.options) {
      if (["domain", "layers"].includes(option.value)) {
        option.disabled = true;
        option.textContent += " · 重启横评服务后可选";
      }
    }
  }
  if (!compiledRevisionAvailable) {
    for (const option of values.adaptive_schema.options) {
      if (["compiled", "verified"].includes(option.value)) {
        option.disabled = true;
        option.textContent += " · 重启横评服务后可选";
      }
    }
  }
  if (!semanticRevisionAvailable) {
    const option = values.adaptive_schema.querySelector('option[value="semantic"]');
    option.disabled = true;
    option.textContent += " · 重启横评服务后可选";
  }
  if (!fieldRevisionAvailable) {
    const opt = values.adaptive_schema.querySelector('option[value="revision"]');
    opt.disabled = true;
    opt.textContent += " · 重启横评服务后可选";
  }
  if (!fieldSearchAvailable) {
    for (const option of values.adaptive_schema.options) {
      if (["aware", "recall"].includes(option.value)) {
        option.disabled = true;
        option.textContent += " · 重启横评服务后可选";
      }
    }
  }
  if (!directAvailable) {
    for (const el of [preset, values.reranker])
      for (const opt of el.options)
        if (["DMSA 原句直答实验", "qwen3-8b-direct"].includes(opt.value)) opt.disabled = true;
  }
  if (!verificationAvailable) {
    for (const el of [preset, values.reranker])
      for (const opt of el.options)
        if (["DMSA 证据核验实验", "qwen3-8b-check"].includes(opt.value)) opt.disabled = true;
  }
  if (!trialsAvailable) {
    for (const el of [preset, values.lexical, values.reranker]) {
      for (const opt of el.options)
        if (["DMSA 检索优化实验", "cjk23-joint", "cjk23-protect", "qwen3-8b-pre"].includes(opt.value))
          opt.disabled = true;
    }
  }
  const note = h("p", { class: "muted" });
  function sync() {
    grid.hidden = preset.value === "legacy";
    const isolated = ["none", "oracle"].includes(values.extraction.value);
    for (const [key, control] of Object.entries({ ...switches, ...values })) {
      control.disabled = isolated && key !== "extraction";
    }
    for (const k of children) {
      const inactive = isolated || switches.scope_revision.value === "0";
      values[k].disabled = inactive || !conditionsAvailable;
      if (inactive) values[k].value = "off";
    }
    values.fusion.disabled = isolated || values.embedding.value === "off";
    if (values.fusion.disabled) values.fusion.value = "off";
    note.textContent =
      values.reranker.value === "qwen3-8b-direct" && !isolated
        ? "同义词随首轮检索展开。核验通过的完整短句可直接用于本机 8B 回答。仅支持原始对话，需关闭多证据组合和 RSI。"
        : values.reranker.value === "qwen3-8b-check" && !isolated
          ? "核验原件后再回答。证据不足或冲突时请求澄清。仅支持原始对话，需关闭多证据组合和 RSI。"
          : preset.value === "file"
            ? "当前使用 dmsa.toml 的横评配置。保存会把开关复制到本项目，之后修改文件不会影响已保存的项目。"
            : grid.hidden
              ? "保留旧版运行方式。选择预设后启用独立配置。"
              : isolated
                ? "此组跳过检索。F 组需要逐题核准的证据和统一回答模型，不进入榜单。"
                : "向量模型开启且混合检索关闭时，仅由向量召回。模型均在本机运行，缺少模型将报告失败。";
    if (children.some(k => values[k].value !== "off"))
      note.textContent = "子实验使用本机 Qwen3 8B，仅处理当题可见用户消息，不提交正式修订。字段排序需关闭其他精排和多证据组合。";
  }
  function apply(key) {
    for (const k of children) values[k].value = "off";
    const [count, lexical, embedding = "off", fusion = "off", reranker = "off", extraction = "raw"] =
      presets[key];
    Object.values(switches).forEach((el, i) => (el.value = i < count ? "1" : "0"));
    for (const [k, v] of Object.entries({ lexical, embedding, fusion, reranker, extraction, rsi: "off" }))
      values[k].value = v;
  }
  function fill(config) {
    for (const [k, el] of Object.entries(switches)) el.value = String(config.features[k]);
    for (const [k, el] of Object.entries(values)) el.value = config[k] ?? "off";
  }
  preset.value = legacy ? "legacy" : initial ? "custom" : defaults ? "file" : "DMSA 核心创新版";
  if (preset.value === "file") fill(defaults);
  else apply("DMSA 核心创新版");
  if (initial) {
    for (const key of Object.keys(presets)) {
      apply(key);
      if (
        Object.entries(switches).every(([k, el]) => Number(el.value) === initial.features[k]) &&
        Object.entries(values).every(([k, el]) => el.value === (initial[k] ?? "off"))
      ) {
        preset.value = key;
        break;
      }
    }
    fill(initial);
    if (
      defaults &&
      base.version === "dmsa.toml" &&
      Object.keys(switches).every((k) => initial.features[k] === defaults.features[k]) &&
      Object.keys(values).every((k) => initial[k] === defaults[k])
    )
      preset.value = "file";
  }
  preset.onchange = () => {
    if (preset.value === "file") fill(defaults);
    if (presets[preset.value]) {
      apply(preset.value);
      if (!base.id && (!name.value || presets[name.value])) name.value = preset.value;
    }
    sync();
  };
  grid.onchange = () => {
    preset.value = "custom";
    sync();
  };
  sync();
  function collect() {
    if (preset.value === "legacy") return {};
    const isolated = ["none", "oracle"].includes(values.extraction.value);
    const features = Object.fromEntries(
      Object.entries(switches).map(([key, el]) => [key, isolated ? 0 : Number(el.value)]),
    );
    const config = Object.fromEntries(Object.entries(values).map(([key, el]) => [key, el.value]));
    if (["rank", "aware", "recall", "revision", "semantic", "compiled", "verified", "domain", "layers"].includes(config.adaptive_schema) &&
        (config.reranker !== "off" || features.evidence_sets))
      throw Error("字段排序需要关闭其他精排和多证据组合。");
    for (const k of children) if (config[k] === "off") delete config[k];
    if (isolated)
      Object.assign(config, {
        embedding: "off",
        lexical: "legacy",
        fusion: "off",
        reranker: "off",
        rsi: "off",
      });
    return { retrieval: { version: 2, features, ...config } };
  }
  return {
    node: h(
      "section",
      { class: "stack" },
      h("strong", {}, "DMSA 功能开关"),
      field("DMSA 实验预设", preset),
      conditionsAvailable ? null : h("p", { class: "muted" },
        "当前服务仅能查看 01 子实验。请在评测结束后重启横评服务，再编辑子开关。"),
      trialsAvailable
        ? null
        : h("p", { class: "muted" }, "当前服务尚未加载新版检索实验，重启横评服务后可选。"),
      grid,
      note,
    ),
    collect,
  };
}

export function auditPanel(audit, result) {
  const stages = audit?.stages || [];
  const opts = audit?.requested;
  const details = h(
    "details",
    {},
    h("summary", {}, "查看实际配置、通道与证据编号"),
    code(audit || "历史未知"),
  );
  const items = [...Object.entries(labels)].map(([key, label]) => {
    const value = result?.dimensions?.[key];
    return h("span", {}, label + " " + (value == null ? "—" : value ? "✓" : "✗"));
  });
  const states = { recheck: "lookup", evidence_sets: "groups", source_span: "span" };
  const flags = opts?.features
    ? Object.entries(names).map(([key, name]) => {
        const hits = stages.filter((s) => s.stage === (states[key] || key));
        if (key === "recheck" && stages.some((e) => e.stage === "lookup_skipped"))
          return h("span", {}, "主动补查 · 已检查，无需补查");
        return h(
          "span",
          {},
          name +
            " · " +
            (!opts.features[key]
              ? "关闭"
              : !hits.length
                ? "未观察到调用"
                : hits.some((s) => s.count)
                  ? "已处理候选"
                  : "已调用，结果为空"),
        );
      })
    : [];
  return h(
    "div",
    { class: "stack" },
    result?.unsupported ? h("strong", { class: "alert alert-bad" }, "无依据猜中，未计为通过") : null,
    result?.dimensions ? h("div", { class: "form-grid" }, items) : null,
    flags.length ? h("div", { class: "form-grid" }, flags) : null,
    audit?.conditions ? h("span", {}, "条件实验 · " + audit.conditions.messages.length +
      " 条消息 · 候选字段 " + audit.conditions.messages.reduce((n,m) => n + (m.fields?.length || 0), 0) +
      " · 校验拒绝 " + audit.conditions.messages.filter(m => m.rejected).length +
      (audit.conditions.changed == null ? "" : audit.conditions.changed ? " · 已调整顺序" : " · 顺序不变")) : null,
    opts?.embedding && opts.embedding !== "off"
      ? h(
          "span",
          {},
          opts.embedding +
            " · 写入 " +
            (audit.vectors ?? "—") +
            " 条向量 · 查询 " +
            (audit.query_vectors ?? "—") +
            " 次",
        )
      : null,
    audit?.verification
      ? h(
          "span",
          {},
          "证据核验 · " +
            { supported: "有依据", unknown: "缺少依据，已请求澄清", conflict: "证据冲突，已请求澄清" }[
              audit.verification.state
            ] +
            " · 核验调用 " +
            audit.verification.calls +
            " 次" +
            (audit.verification.reused
              ? " · 原句直答"
              : audit.verification.answer_calls
                ? " · 另行生成回答"
                : "") +
            (audit.verification.supplemented ? " · 已补查" : ""),
        )
      : null,
    audit?.rerank?.state
      ? h(
          "span",
          {},
          {
            idle: "装包前精排未触发",
            discarded: "候选已改变，放弃精排",
            fallback: "精排失败，使用原排序",
            ready: "候选不足，保留原排序",
            applied: audit.rerank.changed ? "装包前精排已改变顺序" : "装包前精排保留原顺序",
          }[audit.rerank.state] || "精排状态待核对",
        )
      : audit?.rerank?.calls
        ? h("span", {}, audit.rerank.changed ? "精排已改变顺序" : "精排未改变顺序")
        : null,
    details,
  );
}
