// API 客户端：统一注入令牌、规范化错误、支持取消与并发去重。

const TOKEN_KEY = "dmsa.console.token";

export class ApiError extends Error {
  constructor(status, detail, code) {
    super(detail || `请求失败（${status}）`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.code = code || null;
  }
}

let memoryToken = "";

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return memoryToken;
  }
}

export function setToken(value) {
  try {
    if (value) localStorage.setItem(TOKEN_KEY, value);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    // 隐私模式下 localStorage 可能不可用；退化为内存令牌。
  }
  memoryToken = value;
}

function authHeaders() {
  const token = getToken() || memoryToken;
  return token ? { authorization: `Bearer ${token}` } : {};
}

function buildUrl(path, query) {
  const url = new URL(path, window.location.origin);
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value === null || value === undefined || value === "") continue;
      if (Array.isArray(value)) value.forEach((item) => url.searchParams.append(key, String(item)));
      else url.searchParams.set(key, String(value));
    }
  }
  return url.pathname + url.search;
}

async function request(method, path, { query, body, signal } = {}) {
  const init = {
    method,
    headers: { accept: "application/json", ...authHeaders() },
    signal,
  };
  if (body !== undefined) {
    init.headers["content-type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(buildUrl(path, query), init);
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new ApiError(0, "网络请求失败，请确认控制台仍在运行");
  }
  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = { detail: text.slice(0, 400) };
    }
  }
  if (!response.ok) {
    throw new ApiError(response.status, payload?.detail, payload?.code);
  }
  return payload;
}

export const api = {
  get: (path, options) => request("GET", path, options),
  post: (path, body, options) => request("POST", path, { ...options, body }),
  patch: (path, body, options) => request("PATCH", path, { ...options, body }),
  put: (path, body, options) => request("PUT", path, { ...options, body }),
  del: (path, options) => request("DELETE", path, options),
};

/**
 * 创建一个可复用的取消控制器：视图切换时调用 abort()。
 * @returns {{signal: AbortSignal, abort: () => void, fresh: () => AbortSignal}}
 */
export function abortScope() {
  let controller = new AbortController();
  return {
    get signal() {
      return controller.signal;
    },
    abort() {
      controller.abort();
      controller = new AbortController();
    },
    fresh() {
      controller.abort();
      controller = new AbortController();
      return controller.signal;
    },
  };
}

/** 把 ApiError 变成可展示的中文短句。 */
export function describeError(error) {
  if (!error) return "未知错误";
  if (error.name === "AbortError") return "已取消";
  if (error instanceof ApiError) {
    if (error.status === 401) return "未授权：请在命令面板中设置访问令牌";
    if (error.status === 403) return describeForbidden(error);
    if (error.status === 404) return "接口或资源不存在";
    if (error.status === 503) return error.detail || "后端暂不可用";
    return error.detail || `请求失败（${error.status}）`;
  }
  return error.message || String(error);
}

/** 403 专属翻译：能力开关给足中文指引，跨站拒绝说明原因。 */
function describeForbidden(error) {
  const detail = error.detail || "";
  const capability = /capability '([a-z]+)' is disabled/i.exec(detail);
  if (capability) {
    const flags = { writes: "--allow-writes", jobs: "--allow-jobs", models: "--allow-models" };
    const flag = flags[capability[1]] || "对应的 --allow 开关";
    return `该操作需要重启控制台并开启 ${flag}（当前未开启）`;
  }
  if (/cross-origin/i.test(detail)) return "请求被跨站校验拒绝：请从控制台页面本身发起操作";
  return detail || "该能力未开启（需要对应的 --allow 开关）";
}
