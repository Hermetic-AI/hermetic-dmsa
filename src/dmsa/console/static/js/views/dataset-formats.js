// 用字段结构识别记录，不依赖数据集名称、目录名或固定分组。
export const keys = ["case_id", "sessions", "query", "ground_truth", "category"];
export const standard = Object.fromEntries(keys.map((k) => [k, "$." + k]));
export const labels = {
  case_id: "记录编号",
  sessions: "历史对话",
  query: "问题",
  ground_truth: "参考答案",
  category: "类别",
  questions: "问题列表",
  question_id: "子题编号（可选）",
  split: "分组（可选）",
  keywords: "参考关键词（可选）",
};
export const aliases = {
  case_id: ["case_id", "id", "record_id", "question_id", "sample_id", "arc_id"],
  sessions: ["sessions", "messages", "history", "conversation", "turns", "haystack_sessions"],
  questions: ["questions", "qa", "probes", "queries"],
  query: ["query", "question", "prompt", "text"],
  ground_truth: ["ground_truth", "answer", "expected_answer", "reference", "target"],
  category: ["category", "scenario", "question_type", "type", "topic"],
  question_id: ["question_id", "id", "probe_id"],
  keywords: ["answer_keywords", "expected_reply_contains"],
  split: ["split", "partition", "subset"],
};

export function extract(obj, path) {
  if (!path) return undefined;
  if (!/^\$(?:\.[\w\u4e00-\u9fff-]+|\[(?:\d+|\*)\])*$/.test(path))
    throw Error("本地解析支持 $.字段、数组下标和 [*]。");
  let values = [obj];
  for (const token of path.slice(1).match(/[^.\[\]]+/g) || []) {
    values =
      token === "*"
        ? values.flatMap((v) => (Array.isArray(v) ? v : []))
        : values.map((v) => (v != null && Object.hasOwn(v, token) ? v[token] : undefined));
  }
  return path.includes("[*]") ? values : values[0];
}

function findPath(row, key, fallback = "") {
  const field = aliases[key].find((k) => Object.hasOwn(row, k));
  return field ? "$." + field : fallback;
}
export function infer(rows) {
  const first = rows[0];
  if (!first || typeof first !== "object" || Array.isArray(first))
    throw Error("需要一个 JSON 对象、对象数组，或每行一个对象的 JSONL 文件。");
  const list = findPath(first, "questions", "$.questions");
  const nested = Array.isArray(extract(first, list));
  const questionFields = Object.create(null);
  if (nested)
    for (const row of rows) {
      const questions = extract(row, list);
      if (Array.isArray(questions))
        for (const item of questions)
          if (item && typeof item === "object")
            for (const key of Object.keys(item)) questionFields[key] = true;
    }
  const sample = nested ? questionFields : first;
  const paths = {
    case_id: findPath(first, "case_id", "$.case_id"),
    sessions: findPath(first, "sessions", "$.sessions"),
    category: findPath(first, "category", nested ? "" : "$.category"),
    split: findPath(first, "split"),
    questions: list,
    query: findPath(sample, "query", "$.query"),
    ground_truth: findPath(sample, "ground_truth", nested ? "$.answer" : "$.ground_truth"),
    keywords: findPath(sample, "keywords"),
    question_id: findPath(sample, "question_id"),
  };
  return { nested, paths };
}

export function groups(rows, path) {
  const values = new Set();
  if (path)
    for (const row of rows) {
      const value = extract(row, path);
      if (value != null && String(value).trim()) values.add(String(value));
    }
  return [...values];
}

function history(sessions, fail) {
  if (!Array.isArray(sessions)) fail("找不到历史对话数组，请检查历史对话映射。");
  const messages = [];
  for (const s of sessions) {
    if (typeof s === "string" || Array.isArray(s) || s?.content != null || s?.messages || s?.turns) {
      messages.push(s);
      continue;
    }
    if (!s || typeof s !== "object" || !("user" in s || "assistant" in s))
      fail("对话应为文字、消息或会话数组。");
    for (const role of ["user", "assistant"])
      if (s[role]) {
        if (typeof s[role] !== "string" || !s[role].trim()) fail("对话内容必须是非空文字。");
        messages.push({ role, content: s[role].trim() });
      }
  }
  return sessions.some((s) => s?.user || s?.assistant) ? [messages] : messages;
}

export function prepare(rows, { nested, paths, part }, filename) {
  const info = { records: rows.length, no_probe: 0, no_answer: 0, other_split: 0, keyword_cases: 0 };
  const ids = new Set(),
    result = [],
    seen = new Set();
  let bytes = 0;
  for (const [i, row] of rows.entries()) {
    const fail = (message) => {
      throw Error("第 " + (i + 1) + " 条记录 · " + message);
    };
    if (part && String(extract(row, paths.split)) !== part) {
      info.other_split++;
      continue;
    }
    const recordId = extract(row, paths.case_id);
    if (!["string", "number"].includes(typeof recordId) || !String(recordId).trim())
      fail("缺少记录编号，请检查映射。");
    const id = String(recordId).trim();
    if (seen.has(id)) fail("记录编号重复。");
    seen.add(id);
    const list = nested ? extract(row, paths.questions) : [row];
    if (!Array.isArray(list)) fail("找不到问题列表，请核对问题列表的字段路径。");
    if (!list.length) {
      info.no_probe++;
      continue;
    }
    const sessions = history(extract(row, paths.sessions), fail);
    for (const [pos, q] of list.entries()) {
      if (!q || typeof q !== "object" || Array.isArray(q)) fail("问题应为对象。");
      const query = extract(q, paths.query);
      if (typeof query !== "string" || !query.trim()) fail("问题正文为空，请检查问题映射。");
      let answer = extract(q, paths.ground_truth);
      if (nested && (answer == null || answer === "" || (Array.isArray(answer) && !answer.length))) {
        const words = extract(q, paths.keywords);
        if (words == null || (Array.isArray(words) && !words.length)) {
          info.no_answer++;
          continue;
        }
        if (!Array.isArray(words) || words.some((w) => typeof w !== "string" || !w.trim()))
          fail("参考关键词应为文字数组。");
        answer = words.map((w) => w.trim()).join("、");
        info.keyword_cases++;
      }
      const answers = Array.isArray(answer) ? answer : [answer];
      if (
        !answers.length ||
        answers.some((a) => !["string", "number", "boolean"].includes(typeof a) || !String(a).trim())
      )
        fail("参考答案为空或格式不符。");
      const case_id = nested ? id + "/" + (extract(q, paths.question_id) ?? pos + 1) : id;
      if (ids.has(case_id)) fail("题号重复。");
      ids.add(case_id);
      const category = extract(row, paths.category) ?? q.category ?? q.question_type ?? "general";
      const item = { case_id, sessions, query, ground_truth: answer, category };
      for (const field of ["context", "rubric"])
        if (!nested && Object.hasOwn(row, field)) item[field] = row[field];
      const line = JSON.stringify(item);
      bytes += new TextEncoder().encode(line).length + 1;
      if (bytes > 32 * 1048576) fail("转换后超过 32 MiB，请选择较小分组或拆分文件。");
      result.push(line);
    }
  }
  if (!result.length) throw Error("没有找到有参考答案的题目，请检查分组和字段映射。");
  const content = /\.jsonl$/i.test(filename) ? result.join("\n") : "[" + result.join(",") + "]";
  return {
    data: { filename, content, field_mapping: standard },
    summary: { ...info, total_cases: result.length, items: result.slice(0, 3).map((s) => JSON.parse(s)) },
  };
}
