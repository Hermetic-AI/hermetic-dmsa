#!/usr/bin/env node
// 控制台前端静态工程检查：零依赖、零构建，直接跑在 Node 上。
//
// 覆盖三类仓库现有检查抓不到的缺陷：
// 1. 相对 import 指向不存在的模块（浏览器里只会得到一片空白与一条 404）；
// 2. 具名 import 的名字在目标模块里并不存在（浏览器抛 SyntaxError，整条依赖链断掉）；
// 3. 文件本身语法错误（`node --check` 逐个文件验证）。
// 另外附带一组「路由契约」检查，专门盯住两类人工巡检才发现的问题：
// 路由表的 load 与 start() 的上下文构造参数必须是函数而不是对象，
// 以及能力开关（/api/health）必须在首屏渲染之前拉取。

import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(HERE, "..");
const DEFAULT_ROOT = path.join(REPO_ROOT, "src", "dmsa", "console", "static", "js");

const USAGE = `用法: node tools/frontend_check.mjs [选项]

  --root <dir>   扫描目录（默认 src/dmsa/console/static/js）
  --no-syntax    跳过 node --check 语法检查
  --quiet        只输出问题，不逐文件打印 OK 行
  -h, --help     显示本帮助

退出码: 0 表示全部通过；1 表示存在任何问题；2 表示参数或目录错误。`;

/** 解析命令行参数。 */
function parseArgs(argv) {
  const options = { root: DEFAULT_ROOT, syntax: true, quiet: false, help: false, unknown: "" };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--root") {
      options.root = path.resolve(argv[index + 1] ?? "");
      index += 1;
    } else if (arg.startsWith("--root=")) {
      options.root = path.resolve(arg.slice("--root=".length));
    } else if (arg === "--no-syntax") {
      options.syntax = false;
    } else if (arg === "--quiet") {
      options.quiet = true;
    } else if (arg === "--help" || arg === "-h") {
      options.help = true;
    } else {
      options.unknown = arg;
    }
  }
  return options;
}

/** 递归收集 .js / .mjs 文件（稳定排序）。 */
function collectFiles(root) {
  const found = [];
  const walk = (dir) => {
    const entries = readdirSync(dir, { withFileTypes: true }).sort((a, b) => (a.name < b.name ? -1 : 1));
    for (const entry of entries) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.isFile() && /\.(js|mjs)$/.test(entry.name)) found.push(full);
    }
  };
  walk(root);
  return found.sort();
}

/** 正则字面量可以出现的位置：上一个记号是运算符，或允许后接正则的关键字。 */
const REGEX_KEYWORDS = new Set([
  "return", "typeof", "instanceof", "in", "of", "new", "delete", "void",
  "case", "do", "else", "yield", "await", "throw",
]);
const REGEX_PUNCT = new Set(["(", ",", "=", ":", "[", "!", "&", "|", "?", "{", "}", ";", "+", "-", "*", "%", "<", ">", "~", "^"]);
const IDENT_START = /[A-Za-z_$]/;
const IDENT_PART = /[\w$]/;

/**
 * 去掉注释与正则字面量，保留字符串内容（模块说明符就在字符串里）。
 * 逐字符扫描并跟踪上一个记号，避免把正则里的引号误当成字符串起点。
 */
function stripNoise(source) {
  let out = "";
  let index = 0;
  let lastKind = "start";
  let lastWord = "";
  while (index < source.length) {
    const char = source[index];
    const next = source[index + 1];
    if (char === "/" && next === "/") {
      while (index < source.length && source[index] !== "\n") index += 1;
      continue;
    }
    if (char === "/" && next === "*") {
      index += 2;
      while (index < source.length && !(source[index] === "*" && source[index + 1] === "/")) index += 1;
      index += 2;
      out += " ";
      continue;
    }
    if (char === '"' || char === "'" || char === "`") {
      out += char;
      index += 1;
      while (index < source.length && source[index] !== char) {
        if (source[index] === "\\") {
          out += source[index];
          index += 1;
        }
        out += source[index];
        index += 1;
      }
      out += char;
      index += 1;
      lastKind = "string";
      lastWord = "";
      continue;
    }
    const regexAllowed =
      lastKind === "start" || lastKind === "punct" || (lastKind === "word" && REGEX_KEYWORDS.has(lastWord));
    if (char === "/" && regexAllowed) {
      let cursor = index + 1;
      let inClass = false;
      while (cursor < source.length) {
        const current = source[cursor];
        if (current === "\\") {
          cursor += 2;
          continue;
        }
        if (current === "\n") break;
        if (current === "[") inClass = true;
        else if (current === "]") inClass = false;
        else if (current === "/" && !inClass) break;
        cursor += 1;
      }
      out += "/re/";
      index = cursor + 1;
      while (index < source.length && /[a-z]/i.test(source[index])) index += 1;
      lastKind = "punct";
      lastWord = "";
      continue;
    }
    if (/\s/.test(char)) {
      out += char;
      index += 1;
      continue;
    }
    if (IDENT_START.test(char)) {
      let cursor = index;
      while (cursor < source.length && IDENT_PART.test(source[cursor])) cursor += 1;
      lastWord = source.slice(index, cursor);
      out += lastWord;
      lastKind = "word";
      index = cursor;
      continue;
    }
    out += char;
    lastKind = REGEX_PUNCT.has(char) ? "punct" : "other";
    lastWord = "";
    index += 1;
  }
  return out;
}

/** 把下标换算成行号（1 起始）。 */
function lineOf(source, index) {
  let line = 1;
  for (let cursor = 0; cursor < index && cursor < source.length; cursor += 1) {
    if (source[cursor] === "\n") line += 1;
  }
  return line;
}

/** 深度感知地把文本按顶层分隔符切开。 */
function splitTopLevel(text, separator) {
  const parts = [];
  let depth = 0;
  let current = "";
  let quote = null;
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (quote) {
      current += char;
      if (char === "\\") {
        current += text[index + 1] ?? "";
        index += 1;
      } else if (char === quote) {
        quote = null;
      }
      continue;
    }
    if (char === '"' || char === "'" || char === "`") {
      quote = char;
      current += char;
      continue;
    }
    if (char === "(" || char === "[" || char === "{") depth += 1;
    if (char === ")" || char === "]" || char === "}") depth -= 1;
    if (char === separator && depth === 0) {
      parts.push(current);
      current = "";
      continue;
    }
    current += char;
  }
  parts.push(current);
  return parts;
}

/** 从 `(` 之后取出配对括号内的文本。 */
function callArguments(code, openIndex) {
  let depth = 0;
  let quote = null;
  for (let index = openIndex; index < code.length; index += 1) {
    const char = code[index];
    if (quote) {
      if (char === "\\") index += 1;
      else if (char === quote) quote = null;
      continue;
    }
    if (char === '"' || char === "'" || char === "`") {
      quote = char;
      continue;
    }
    if (char === "(") {
      depth += 1;
      if (depth === 1) continue;
    } else if (char === ")") {
      depth -= 1;
      if (depth === 0) return code.slice(openIndex + 1, index);
    }
  }
  return "";
}

/** 从声明式里取导出名：普通标识符直接取，解构模式取其中的全部标识符。 */
function declaredNames(declarator) {
  const text = declarator.trim();
  if (!text) return [];
  if (text[0] === "{" || text[0] === "[") {
    const closer = text[0] === "{" ? "}" : "]";
    const inner = text.slice(1, text.lastIndexOf(closer));
    const names = [];
    for (const part of splitTopLevel(inner, ",")) {
      const head = part.split(":")[0].split("=")[0].trim();
      const match = head.match(/^[A-Za-z_$][\w$]*/);
      if (match) names.push(match[0]);
    }
    return names;
  }
  const match = text.match(/^[A-Za-z_$][\w$]*/);
  return match ? [match[0]] : [];
}

/**
 * `export const|let|var` 之后的导出名：先取首条声明的名字，
 * 再在同一语句里找顶层逗号，处理 `export const a = 1, b = 2`。
 */
function exportDeclNames(code, start) {
  const names = [];
  let cursor = start;
  let depth = 0;
  let quote = null;
  let expectName = true;
  while (cursor < code.length) {
    const char = code[cursor];
    if (quote) {
      if (char === "\\") cursor += 1;
      else if (char === quote) quote = null;
      cursor += 1;
      continue;
    }
    if (char === '"' || char === "'" || char === "`") {
      quote = char;
      cursor += 1;
      expectName = false;
      continue;
    }
    if (expectName) {
      if (/\s/.test(char)) {
        cursor += 1;
        continue;
      }
      if (IDENT_START.test(char)) {
        let end = cursor;
        while (end < code.length && IDENT_PART.test(code[end])) end += 1;
        names.push(code.slice(cursor, end));
        cursor = end;
      } else if (char === "{" || char === "[") {
        const closer = char === "{" ? "}" : "]";
        let level = 0;
        let end = cursor;
        for (; end < code.length; end += 1) {
          if (code[end] === char) level += 1;
          else if (code[end] === closer) {
            level -= 1;
            if (level === 0) break;
          }
        }
        names.push(...declaredNames(code.slice(cursor, end + 1)));
        cursor = end + 1;
      }
      expectName = false;
      continue;
    }
    if (char === "(" || char === "[" || char === "{") depth += 1;
    else if (char === ")" || char === "]" || char === "}") depth -= 1;
    else if (depth === 0 && char === ",") expectName = true;
    else if (depth === 0 && (char === ";" || char === "\n")) break;
    cursor += 1;
  }
  return names;
}

/**
 * 生成与 code 等长的掩码版本：字符串内容全部换成空格，只保留引号本身。
 * 用它定位 import / export 关键字，避免把字符串里的 "import" 当成语句。
 */
function maskStrings(code) {
  let out = "";
  let index = 0;
  while (index < code.length) {
    const char = code[index];
    if (char === '"' || char === "'" || char === "`") {
      out += char;
      index += 1;
      while (index < code.length && code[index] !== char) {
        if (code[index] === "\\") {
          out += "  ";
          index += 2;
          continue;
        }
        out += " ";
        index += 1;
      }
      out += char;
      index += 1;
      continue;
    }
    out += char;
    index += 1;
  }
  return out;
}

/** 读取 masked 中某个引号位置在 code 里对应的字符串内容。 */
function readString(code, masked, quoteIndex) {
  const quote = masked[quoteIndex];
  if (quote !== '"' && quote !== "'" && quote !== "`") return null;
  let out = "";
  let index = quoteIndex + 1;
  while (index < code.length && code[index] !== quote) {
    if (code[index] === "\\") {
      out += code[index + 1] ?? "";
      index += 2;
      continue;
    }
    out += code[index];
    index += 1;
  }
  return out;
}

/** 跳过 masked 里的空白字符，返回下一个非空白下标。 */
function skipSpace(masked, index) {
  let cursor = index;
  while (cursor < masked.length && /\s/.test(masked[cursor])) cursor += 1;
  return cursor;
}

/** 判断 masked 在 index 处是否是一个独立的单词。 */
function isWordAt(masked, index, word) {
  if (!masked.startsWith(word, index)) return false;
  const before = masked[index - 1] ?? " ";
  const after = masked[index + word.length] ?? " ";
  return !/[\w$]/.test(before) && !/[\w$]/.test(after);
}

/** 解析 import 子句：默认导入、具名导入与命名空间导入。 */
function parseClause(clause) {
  const names = [];
  let hasDefault = false;
  let namespace = false;
  const text = clause.trim();
  const braceStart = text.indexOf("{");
  const braceEnd = text.lastIndexOf("}");
  let head = text;
  if (braceStart !== -1 && braceEnd > braceStart) {
    for (const part of splitTopLevel(text.slice(braceStart + 1, braceEnd), ",")) {
      const local = part.trim().split(/\s+as\s+/)[0].trim();
      if (local) names.push(local);
    }
    head = `${text.slice(0, braceStart)}${text.slice(braceEnd + 1)}`.trim();
  }
  head = head.replace(/,/g, " ").trim();
  if (/^\*\s*as\s+[A-Za-z_$][\w$]*$/.test(head)) {
    namespace = true;
    return { names, hasDefault, namespace };
  }
  for (const token of head.split(/\s+/).filter(Boolean)) {
    if (/^[A-Za-z_$][\w$]*$/.test(token)) hasDefault = true;
  }
  return { names, hasDefault, namespace };
}

/** 收集一个文件里的全部 import（含动态 import）；用掩码定位语句，避免字符串误判。 */
function collectImports(code, masked) {
  const imports = [];
  for (const match of masked.matchAll(/\bimport\b/g)) {
    const start = match.index;
    const cursor = skipSpace(masked, start + match[0].length);
    const char = masked[cursor];
    if (char === "(") {
      const spec = readString(code, masked, skipSpace(masked, cursor + 1));
      if (spec !== null) {
        imports.push({ index: start, specifier: spec, names: [], hasDefault: false, namespace: false });
      }
      continue;
    }
    if (char === '"' || char === "'" || char === "`") {
      const spec = readString(code, masked, cursor);
      if (spec !== null) {
        imports.push({ index: start, specifier: spec, names: [], hasDefault: false, namespace: false });
      }
      continue;
    }
    let depth = 0;
    let fromAt = -1;
    for (let index = cursor; index < masked.length; index += 1) {
      const current = masked[index];
      if (current === "(" || current === "[" || current === "{") depth += 1;
      else if (current === ")" || current === "]" || current === "}") depth -= 1;
      else if (depth === 0 && isWordAt(masked, index, "from")) {
        fromAt = index;
        break;
      } else if (depth === 0 && current === ";") break;
    }
    if (fromAt === -1) continue;
    const spec = readString(code, masked, skipSpace(masked, fromAt + 4));
    if (spec === null) continue;
    imports.push({ index: start, specifier: spec, ...parseClause(code.slice(cursor, fromAt)) });
  }
  return imports;
}

/** 收集一个文件导出的名字、默认导出标记与 `export * from` 目标。 */
function collectExports(code, masked) {
  const names = new Set();
  let hasDefault = false;
  const starFrom = [];
  for (const match of masked.matchAll(/\bexport\b/g)) {
    const cursor = skipSpace(masked, match.index + match[0].length);
    const rest = masked.slice(cursor);
    if (/^default\b/.test(rest)) {
      hasDefault = true;
      continue;
    }
    if (rest.startsWith("*")) {
      let index = skipSpace(masked, cursor + 1);
      let alias = null;
      if (isWordAt(masked, index, "as")) {
        const nameStart = skipSpace(masked, index + 2);
        let nameEnd = nameStart;
        while (nameEnd < masked.length && /[\w$]/.test(masked[nameEnd])) nameEnd += 1;
        alias = code.slice(nameStart, nameEnd);
        index = skipSpace(masked, nameEnd);
      }
      if (!isWordAt(masked, index, "from")) continue;
      const spec = readString(code, masked, skipSpace(masked, index + 4));
      if (spec === null) continue;
      if (alias) names.add(alias);
      else starFrom.push(spec);
      continue;
    }
    if (rest.startsWith("{")) {
      let depth = 0;
      let end = cursor;
      for (; end < masked.length; end += 1) {
        if (masked[end] === "{") depth += 1;
        else if (masked[end] === "}") {
          depth -= 1;
          if (depth === 0) break;
        }
      }
      for (const part of splitTopLevel(code.slice(cursor + 1, end), ",")) {
        const text = part.trim();
        if (!text) continue;
        const pieces = text.split(/\s+as\s+/);
        const exported = (pieces[1] || pieces[0]).trim();
        if (exported === "default") hasDefault = true;
        else names.add(exported);
      }
      continue;
    }
    const fn = rest.match(/^(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)/);
    if (fn) {
      names.add(fn[1]);
      continue;
    }
    const cls = rest.match(/^class\s+([A-Za-z_$][\w$]*)/);
    if (cls) {
      names.add(cls[1]);
      continue;
    }
    const decl = rest.match(/^(?:const|let|var)\b/);
    if (decl) {
      for (const name of exportDeclNames(code, cursor + decl[0].length)) names.add(name);
    }
  }
  return { names, hasDefault, starFrom };
}

/** 解析模块说明符；返回绝对路径（可能不存在）或 null（裸说明符）。 */
function resolveSpecifier(file, specifier) {
  if (!specifier.startsWith("./") && !specifier.startsWith("../")) return null;
  const base = path.resolve(path.dirname(file), specifier);
  for (const candidate of [base, `${base}.js`, `${base}.mjs`, path.join(base, "index.js")]) {
    if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
  }
  return base;
}

/** 读取并缓存模块的导出集合（含 `export * from` 的传递展开）。 */
function exportTable(files, cache, visiting = new Set()) {
  for (const file of files) {
    if (cache.has(file) || visiting.has(file)) continue;
    visiting.add(file);
    const code = stripNoise(readFileSync(file, "utf8"));
    const info = collectExports(code, maskStrings(code));
    for (const specifier of info.starFrom) {
      const target = resolveSpecifier(file, specifier);
      if (!target || !existsSync(target) || !statSync(target).isFile()) continue;
      exportTable([target], cache, visiting);
      const nested = cache.get(target);
      if (!nested) continue;
      for (const name of nested.names) info.names.add(name);
      if (nested.hasDefault) info.hasDefault = true;
    }
    visiting.delete(file);
    cache.set(file, info);
  }
  return cache;
}

/** 路由契约：load / start 的上下文构造参数必须是函数，能力开关必须先于首屏渲染。 */
function contractChecks(root, problems) {
  const main = path.join(root, "main.js");
  if (!existsSync(main)) return;
  const masked = maskStrings(stripNoise(readFileSync(main, "utf8")));
  const isFunctionExpression = (text) => /^(?:async\s+)?(?:function\b|\(|[A-Za-z_$][\w$]*\s*=>)/.test(text.trim());

  for (const match of masked.matchAll(/\bload\s*:\s*([^\n,}]+)/g)) {
    if (!isFunctionExpression(match[1])) {
      problems.push({
        file: main,
        line: lineOf(masked, match.index),
        message: `路由表的 load 必须是函数（懒加载器），实际是：${match[1].trim().slice(0, 60)}`,
      });
    }
  }

  const startMatches = [...masked.matchAll(/\bstart\s*\(/g)];
  if (!startMatches.length) return;
  const lastStart = startMatches[startMatches.length - 1];
  for (const match of startMatches) {
    const args = splitTopLevel(callArguments(masked, match.index + match[0].length - 1), ",");
    if (args.length >= 2 && !isFunctionExpression(args[1])) {
      problems.push({
        file: main,
        line: lineOf(masked, match.index),
        message: `start() 的第二个参数必须是上下文构造函数，实际是：${args[1].trim().slice(0, 60)}`,
      });
    }
  }
  const awaited = [...masked.matchAll(/\bawait\s+bootstrap\s*\(\s*\)/g)].pop();
  const called = [...masked.matchAll(/\bbootstrap\s*\(\s*\)/g)].pop();
  if (called && (!awaited || awaited.index > lastStart.index)) {
    problems.push({
      file: main,
      line: lineOf(masked, called.index),
      message: "能力开关（/api/health）必须在首屏 start() 之前 await 拉取，否则视图会按默认只读状态渲染",
    });
  }
}

/**
 * 语法检查：一次子进程用 vm.SourceTextModule 解析全部模块。
 * 注意不能直接 `node --check file.js`：Node 对 .js 走 CJS 优先 + 模块语法探测，
 * 带 ESM 语法的坏文件会被静默判为通过（实测 exit 0），因此必须按 ESM 显式解析。
 */
function syntaxCheckAll(files) {
  const script = [
    'const vm = require("node:vm");',
    'const fs = require("node:fs");',
    "const failures = [];",
    "for (const file of process.argv.slice(1)) {",
    "  try { new vm.SourceTextModule(fs.readFileSync(file, 'utf8'), { identifier: file }); }",
    "  catch (error) { failures.push([file, String((error && error.message) || error)]); }",
    "}",
    "process.stdout.write(JSON.stringify(failures));",
  ].join("\n");
  const result = spawnSync(
    process.execPath,
    ["--experimental-vm-modules", "--no-warnings", "-e", script, ...files],
    { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 },
  );
  if (result.error || result.status !== 0) return null;
  try {
    return new Map(JSON.parse(result.stdout || "[]"));
  } catch {
    return null;
  }
}

/** 兜底语法检查：把源码从 stdin 喂给 `node --check --input-type=module`。 */
function syntaxCheckOne(file) {
  const result = spawnSync(process.execPath, ["--check", "--input-type=module"], {
    input: readFileSync(file, "utf8"),
    encoding: "utf8",
  });
  if (result.error) return `无法执行 node --check：${result.error.message}`;
  if (result.status === 0) return null;
  return (result.stderr || result.stdout || "语法错误").trim();
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.help) {
    console.log(USAGE);
    return 0;
  }
  if (options.unknown) {
    console.error(`未知参数：${options.unknown}\n\n${USAGE}`);
    return 2;
  }
  if (!existsSync(options.root) || !statSync(options.root).isDirectory()) {
    console.error(`扫描目录不存在：${options.root}`);
    return 2;
  }

  const files = collectFiles(options.root);
  const problems = [];
  const cache = new Map();
  exportTable(files, cache);
  const syntaxFailures = options.syntax ? syntaxCheckAll(files) : new Map();
  const syntaxMode = options.syntax ? (syntaxFailures ? "vm.SourceTextModule" : "node --check --input-type=module") : "跳过";

  const lines = [];
  for (const file of files) {
    const code = stripNoise(readFileSync(file, "utf8"));
    const masked = maskStrings(code);
    const rel = path.relative(options.root, file).split(path.sep).join("/");
    const imports = collectImports(code, masked);
    const info = cache.get(file) ?? { names: new Set(), hasDefault: false };
    const fileProblems = [];

    if (options.syntax) {
      const failure = syntaxFailures ? (syntaxFailures.get(file) ?? null) : syntaxCheckOne(file);
      if (failure) fileProblems.push({ file, line: 0, message: `语法检查失败：${failure}` });
    }

    for (const item of imports) {
      const line = lineOf(code, item.index);
      if (!item.specifier.startsWith("./") && !item.specifier.startsWith("../")) {
        fileProblems.push({
          file,
          line,
          message: `非相对模块说明符「${item.specifier}」：控制台前端必须零依赖、零 CDN`,
        });
        continue;
      }
      const target = resolveSpecifier(file, item.specifier);
      if (!target || !existsSync(target) || !statSync(target).isFile()) {
        fileProblems.push({ file, line, message: `import 的模块不存在：${item.specifier}` });
        continue;
      }
      const targetInfo = cache.get(target);
      if (!targetInfo) continue;
      if (item.hasDefault && !targetInfo.hasDefault) {
        fileProblems.push({ file, line, message: `默认导入「${item.specifier}」但目标模块没有 export default` });
      }
      for (const name of item.names) {
        if (!targetInfo.names.has(name)) {
          const known = [...targetInfo.names].sort().join(", ") || "无";
          fileProblems.push({
            file,
            line,
            message: `具名导入 { ${name} } 在 ${item.specifier} 中不存在（目标导出：${known}）`,
          });
        }
      }
    }

    problems.push(...fileProblems);
    const exported = info.names.size + (info.hasDefault ? 1 : 0);
    lines.push(
      `${fileProblems.length ? "FAIL" : "OK  "} ${rel.padEnd(42)} imports=${String(imports.length).padStart(2)} exports=${String(
        exported,
      ).padStart(2)}`,
    );
  }

  contractChecks(options.root, problems);

  console.log(
    `[frontend_check] root=${path.relative(REPO_ROOT, options.root) || "."} files=${files.length} syntax=${syntaxMode}`,
  );
  if (!options.quiet) for (const line of lines) console.log(line);

  if (!problems.length) {
    console.log(`[frontend_check] 全部通过：${files.length} 个模块，import 全部可解析且具名导出齐全。`);
    return 0;
  }

  console.log(`\n[frontend_check] 发现 ${problems.length} 个问题：`);
  for (const problem of problems) {
    const rel = path.relative(REPO_ROOT, problem.file).split(path.sep).join("/");
    console.log(`  ERROR ${problem.line ? `${rel}:${problem.line}` : rel}  ${problem.message}`);
  }
  return 1;
}

process.exitCode = main();
