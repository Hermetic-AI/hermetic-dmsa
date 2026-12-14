// 徽章：badge / officialBadge / statusBadge。
// 契约：
// - badge(text, {kind = "neutral", dot = true}) → span.badge[.badge-*][.no-dot]；kind 为 neutral 时不加色调类。
// - officialBadge(payload) → span.official-badge。文案固定为「官方成绩：null · 本地代理指标」
//   （后端 with_official_badge 强制 official_score 为 null，所以文案不随数据变化，也无法被隐藏）；
//   title 里带上 payload.badge 与 payload.evaluation_type，便于核对口径来源。
// - statusBadge(status) 把运行状态映射到 ok / bad / info / warn / neutral。

import { h } from "../dom.js";

const STATUS_KINDS = {
  succeeded: "ok",
  ok: "ok",
  pass: "ok",
  passed: "ok",
  failed: "bad",
  error: "bad",
  rejected: "bad",
  running: "info",
  active: "info",
  pending: "info",
  queued: "info",
  cancelled: "warn",
  warn: "warn",
  warning: "warn",
};

/**
 * 通用徽章。
 * @param {any} text
 * @param {{kind?: string, dot?: boolean}} [options]
 * @returns {HTMLElement}
 */
export function badge(text, { kind = "neutral", dot = true } = {}) {
  const tone = kind && kind !== "neutral" ? `badge-${kind}` : "";
  return h("span", { class: ["badge", tone, dot ? "" : "no-dot"] }, text === undefined || text === null ? "" : text);
}

/**
 * 口径徽章：永远展示，且永远声明「非官方成绩」。
 * @param {{badge?: string, evaluation_type?: string, official_score?: null}} [payload]
 * @returns {HTMLElement}
 */
export function officialBadge(payload) {
  const data = payload || {};
  const badgeText = data.badge || "本地代理指标 · 非官方成绩";
  const evaluationType = data.evaluation_type || "unknown";
  return h(
    "span",
    {
      class: "official-badge",
      title: `badge: ${badgeText} · evaluation_type: ${evaluationType}`,
    },
    "官方成绩：null · 本地代理指标",
  );
}

/**
 * 状态徽章。
 * @param {any} status
 * @returns {HTMLElement}
 */
export function statusBadge(status) {
  const raw = status === undefined || status === null || status === "" ? "unknown" : String(status);
  return badge(raw, { kind: STATUS_KINDS[raw.toLowerCase()] || "neutral" });
}
