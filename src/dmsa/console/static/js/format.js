// 格式化：数字、百分比、字节、时间与标识符。全部纯函数，便于在图表与表格复用。

const NUMBER = new Intl.NumberFormat("zh-CN");
const COMPACT = new Intl.NumberFormat("zh-CN", { notation: "compact", maximumFractionDigits: 1 });

/** 千分位整数。 */
export function num(value, digits = 0) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return digits === 0 ? NUMBER.format(Math.round(n)) : n.toFixed(digits);
}

/** 紧凑计数：1.2万 / 3.4亿。 */
export function compact(value) {
  const n = Number(value);
  return Number.isFinite(n) ? COMPACT.format(n) : "—";
}

/** 百分比：入参为 0..1。 */
export function percent(value, digits = 1) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return `${(n * 100).toFixed(digits)}%`;
}

/** 已按 0..100 给出的数值显示为百分比。 */
export function ratio(value, digits = 1) {
  const n = Number(value);
  return Number.isFinite(n) ? `${n.toFixed(digits)}%` : "—";
}

/** 字节数。 */
export function bytes(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let idx = 0;
  let size = n;
  while (size >= 1024 && idx < units.length - 1) {
    size /= 1024;
    idx += 1;
  }
  return `${size.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

/** 毫秒时长。 */
export function duration(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n)) return "—";
  if (n < 1000) return `${n.toFixed(n < 10 ? 1 : 0)} ms`;
  if (n < 60_000) return `${(n / 1000).toFixed(1)} s`;
  if (n < 3_600_000) return `${Math.floor(n / 60_000)}m ${Math.round((n % 60_000) / 1000)}s`;
  return `${(n / 3_600_000).toFixed(1)} h`;
}

function toDate(value) {
  if (value === null || value === undefined || value === "") return null;
  if (value instanceof Date) return value;
  if (typeof value === "number") {
    // 秒级时间戳（后端 SQLite）与毫秒级都兼容。
    return new Date(value > 1e12 ? value : value * 1000);
  }
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/** 绝对时间。 */
export function datetime(value) {
  const date = toDate(value);
  if (!date) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

/** 相对时间：3 分钟前 / 2 天后。 */
export function relative(value) {
  const date = toDate(value);
  if (!date) return "—";
  const diff = (date.getTime() - Date.now()) / 1000;
  const abs = Math.abs(diff);
  const units = [
    [60, "秒"],
    [3600, "分钟"],
    [86400, "小时"],
    [86400 * 30, "天"],
    [86400 * 365, "个月"],
  ];
  let unit = units[0];
  for (const candidate of units) {
    if (abs >= candidate[0]) unit = candidate;
  }
  const amount = Math.max(1, Math.round(abs / unit[0]));
  const suffix = diff < 0 ? "前" : "后";
  return `${amount} ${unit[1]}${suffix}`;
}

/** 截断长标识符。 */
export function shortId(value, length = 8) {
  const text = String(value ?? "");
  return text.length <= length ? text : `${text.slice(0, length)}…`;
}

/** 截断长文本。 */
export function truncate(value, length = 120) {
  const text = String(value ?? "").replace(/\s+/g, " ").trim();
  return text.length <= length ? text : `${text.slice(0, length)}…`;
}

/** 把 snake_case / 点分指标名转成可读标签。 */
export function label(key) {
  return String(key ?? "")
    .replace(/[_.]/g, " ")
    .replace(/\bms\b/g, "ms")
    .replace(/\s+/g, " ")
    .trim();
}

/** 指标值的统一显示：比例类保留 3 位，其余按量级。 */
export function metricValue(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  if (Number.isInteger(n)) return num(n);
  if (Math.abs(n) < 1) return n.toFixed(3);
  if (Math.abs(n) < 100) return n.toFixed(2);
  return num(n, 1);
}

/** 词表：常见指标的中文名。 */
const METRIC_NAMES = {
  evidence_recall: "证据召回",
  ndcg: "NDCG",
  misleading_memory_rate: "误导记忆率",
  localization_accuracy: "定位准确率",
  agent_reported_resolved_rate: "Agent 报告解决率",
  agent_reported_test_pass_rate: "测试通过率",
  mean_tokens: "平均 token",
  total_cost_usd: "总成本 (USD)",
  latency_seconds: "耗时 (s)",
  mrr: "MRR",
  recall_any: "Recall@any",
  recall_all: "Recall@all",
  mean_search_ms: "平均检索耗时",
  task_count: "任务数",
  resolved_rate: "解决率",
  row_count: "行数",
};

export function metricLabel(key) {
  const raw = String(key ?? "");
  const base = raw.split(".").pop() ?? raw;
  const stripped = base.replace(/@\d+$/, "");
  if (METRIC_NAMES[base]) return METRIC_NAMES[base];
  if (METRIC_NAMES[stripped]) {
    const at = base.match(/@(\d+)$/);
    return at ? `${METRIC_NAMES[stripped]}@${at[1]}` : METRIC_NAMES[stripped];
  }
  return label(raw);
}
