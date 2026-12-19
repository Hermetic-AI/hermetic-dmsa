// 文件夹只读取所选主文件及已识别的清单和校验材料，其他文件不会传给服务器。
import { extract } from "./dataset-formats.js";

export async function readText(file) {
  if (!file || file.size > 32 * 1048576) throw Error("请选择不超过 32 MiB 的文件。");
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    throw Error(file.name + " 无法读取，请检查文件权限和 UTF-8 编码。");
  }
}

function parse(text, source) {
  try {
    return JSON.parse(text);
  } catch {
    throw Error(source + " 的 JSON 语法有误，请检查引号、逗号和括号。");
  }
}
export function records(content, filename) {
  if (!content.trim()) throw Error(filename + " 是空文件。");
  if (/\.jsonl$/i.test(filename)) {
    const items = [];
    for (const [index, line] of content.split(/\r?\n/).entries()) {
      if (line.trim()) items.push(parse(line, filename + " 第 " + (index + 1) + " 行"));
    }
    return items;
  }
  const obj = parse(content, filename);
  return Array.isArray(obj) ? obj : [obj];
}

export function directory(files) {
  const paths = new Map();
  for (const f of files) {
    const key = f.webkitRelativePath.split("/").slice(1).join("/");
    if (!key || !/\.jsonl?$/i.test(key)) continue;
    if (paths.has(key)) throw Error("文件夹存在重名文件，请重新选择。");
    paths.set(key, f);
  }
  const candidates = [...paths.keys()].filter(
    (p) =>
      !/(^|\/)(manifest|schema|.*\.schema|quality_report|data_quality|source_manifest|run_config)\.json$/i.test(
        p,
      ),
  );
  if (!candidates.length) throw Error("目录里没有可选的 JSON 或 JSONL 数据文件。");
  // 优先显示根目录的数据。多份独立文件由用户明确选择，避免混入别的分组。
  candidates.sort((a, b) => a.split("/").length - b.split("/").length || a.localeCompare(b));
  const top = candidates.filter((p) => !p.includes("/"));
  return {
    paths,
    candidates,
    initial: top.length === 1 ? top[0] : candidates.length === 1 ? candidates[0] : "",
  };
}

export async function verifyFolder(folder, path, rows, { paths, nested }) {
  const prefix = path.slice(0, path.lastIndexOf("/") + 1);
  const files = new Map(
    [...folder.paths].filter(([p]) => p.startsWith(prefix)).map(([p, f]) => [p.slice(prefix.length), f]),
  );
  const filename = files.get(path.slice(prefix.length)).name;
  const json = async (p) => parse(await readText(files.get(p)), p);
  if (!files.has("manifest.json")) return { lines: ["未提供清单，按所选文件校验。"], verified: false };
  const m = await json("manifest.json");
  if (!m || typeof m !== "object" || Array.isArray(m)) throw Error("manifest.json 应为一个对象。");
  const stem = filename.replace(/\.jsonl?$/i, "");
  const main = m.data_file || m.main_file;
  if (main && main !== filename) throw Error("清单标明的主文件为 " + main + "，请重新选择主文件。");
  const counts = m.counts || {};
  const lines = [];
  const expected = counts[stem] ?? counts.records ?? m.record_count;
  const questionKey = paths.questions.split(".").pop();
  const sessionKey = paths.sessions.split(".").pop();
  const countOf = (key) => rows.reduce((n, row) => n + (extract(row, key)?.length || 0), 0);
  for (const [key, total, n] of [
    ["记录", expected, rows.length],
    ["问题", nested ? counts[questionKey] : null, nested ? countOf(paths.questions) : 0],
    ["对话", counts[sessionKey], countOf(paths.sessions)],
  ]) {
    if (total == null) continue;
    if (total !== n) throw Error("清单中的" + key + "数与 " + filename + " 不一致。");
    lines.push(key + "数一致 · " + n);
  }
  const digest = m[stem + "_sha256"] ?? m.files?.[filename]?.sha256 ?? m.sha256;
  if (typeof digest === "string") {
    if (!globalThis.crypto?.subtle) throw Error("请使用本机控制台或 HTTPS 核对文件指纹。");
    const hash = await crypto.subtle.digest("SHA-256", await files.get(filename).arrayBuffer());
    const actual = Array.from(new Uint8Array(hash), (b) => b.toString(16).padStart(2, "0")).join("");
    if (actual !== digest.toLowerCase()) throw Error(filename + " 与清单的指纹不符，请检查数据版本。");
    lines.push("主文件指纹一致");
  }
  const declared =
    m.schema_file ||
    Object.entries(m).find(
      ([k, v]) => k.endsWith("_schema") && typeof v === "string" && /\.json$/.test(v),
    )?.[1];
  const schemaPath =
    declared ||
    [...files.keys()].find(
      (p) => p === "schema.json" || p === "schema/" + stem.replace(/s$/, "") + ".schema.json",
    );
  if (schemaPath) {
    if (!files.has(schemaPath)) throw Error("缺少清单声明的字段规范 " + schemaPath);
    const schema = await json(schemaPath);
    if (Array.isArray(schema?.required)) {
      for (const [i, row] of rows.entries()) {
        const missing = schema.required.find((k) => !Object.hasOwn(row, k));
        if (missing) throw Error("第 " + (i + 1) + " 条记录缺少字段 " + missing + "。");
      }
      lines.push("已核对 " + schema.required.length + " 个顶层必填字段");
    }
  }
  const expectedGroups = counts["split_" + stem] ?? counts.split_records;
  const indexed = new Map(rows.map((r) => [String(extract(r, paths.case_id)), r]));
  const seen = new Set(),
    groups = [];
  if (paths.split && (expectedGroups || m.split_indexes)) {
    for (const [p, file] of files) {
      const match = /^splits\/([^/]+)\.jsonl$/i.exec(p);
      if (!match) continue;
      const group = match[1];
      const entries = records(await readText(file), p);
      for (const [i, e] of entries.entries()) {
        const id = String(extract(e, paths.case_id) ?? e.id);
        const row = indexed.get(id);
        if (
          !row ||
          seen.has(id) ||
          String(extract(row, paths.split)) !== group ||
          (extract(e, paths.split) != null && String(extract(e, paths.split)) !== group) ||
          (e.subject_id != null && row.subject_id !== e.subject_id)
        )
          throw Error(p + " 第 " + (i + 1) + " 条编号重复、分组或用户与主文件不符。");
        seen.add(id);
      }
      if (expectedGroups?.[group] != null && expectedGroups[group] !== entries.length)
        throw Error(p + " 数量与清单不符。");
      groups.push(group + " " + entries.length + " 条");
    }
    if (seen.size !== rows.length)
      throw Error("分组索引不完整，覆盖 " + seen.size + " / " + rows.length + " 条。");
    lines.push("分组索引一致 · " + groups.sort().join("，"));
  }
  const quality =
    m.data_quality_report || ["reports/data_quality.json", "quality_report.json"].find((p) => files.has(p));
  if (quality) {
    if (!files.has(quality)) throw Error("缺少清单声明的质量报告。");
    const q = await json(quality);
    if (!q || (q.dataset_version && m.version && q.dataset_version !== m.version))
      throw Error("质量报告版本不一致。");
    if (Array.isArray(q.checks) && q.checks.some((x) => x.passed === false))
      throw Error("质量报告存在未通过的检查。");
    if (q.review_queue?.pending != null)
      lines.push("质量报告 · 待人工复核 " + q.review_queue.pending + " 项");
  }
  if (m.label_level === "DRAFT" || m.test_frozen === false)
    lines.push("草稿或未冻结的测试集，请勿用于正式排名。");
  const verified = lines.length > 0;
  if (!verified) lines.push("清单未提供可核对的条目，已按主文件校验。");
  if (m.version) lines.unshift("版本 " + m.version);
  return { lines, verified, version: m.version };
}
