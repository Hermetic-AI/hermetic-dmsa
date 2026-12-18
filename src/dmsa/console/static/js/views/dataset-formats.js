export const keys = ["case_id", "sessions", "query", "ground_truth", "category"];
const travel = ["question_id", "haystack_sessions", "question", "answer", "question_type"];
export const presets = {
  标准格式: keys,
  "FH 差旅（转换后）": travel,
  LongMemEval: travel,
  "LoCoMo（按题展开）": ["sample_id", "conversation", "question", "answer", "category"],
  "BEAM（按题展开）": ["id", "history", "question", "answer", "category"],
};
export function extract(obj, path) {
  if (!/^\$(?:\.[\w\u4e00-\u9fff-]+|\[(?:\d+|\*)\])*$/.test(path))
    throw Error("本地预览支持 $.字段、数组下标和 [*]。");
  let values = [obj];
  for (const token of path.slice(1).match(/[^.\[\]]+/g) || []) {
    values =
      token === "*" ? values.flatMap((v) => (Array.isArray(v) ? v : [])) : values.map((v) => v?.[token]);
  }
  return path.includes("[*]") ? values : values[0];
}
