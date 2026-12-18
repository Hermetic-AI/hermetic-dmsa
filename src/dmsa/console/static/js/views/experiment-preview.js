// 与线上结果隔离。仅在显式选择差旅示例时读写标签页存储。
const KEY = "dmsa.eval.preview.v4";
const trips = [
  ["上海", "周五", "19:40", "16:30", "地铁站", "机场", "600", "500", "静安香格里拉", "虹桥宾馆"],
  ["杭州", "明天", "08:20", "10:15", "西湖", "火车站", "550", "450", "城中香格里拉", "西子宾馆"],
  ["北京", "下周二", "22:10", "20:25", "国贸", "望京", "700", "600", "国贸大酒店", "王府饭店"],
  ["广州", "周一", "17:30", "13:20", "会展中心", "天河体育中心", "580", "480", "白天鹅宾馆", "花园酒店"],
  ["深圳", "周四", "09:10", "08:05", "科技园", "深圳北站", "650", "550", "南山希尔顿", "罗湖香格里拉"],
  ["成都", "周六", "11:45", "12:30", "高新区", "太古里", "520", "400", "锦江宾馆", "岷山饭店"],
  ["南京", "周日", "14:50", "15:20", "新街口", "夫子庙", "530", "430", "金陵饭店", "玄武饭店"],
  ["重庆", "周三", "20:45", "19:05", "解放碑", "观音桥", "490", "390", "国贸格兰维", "丽笙世嘉"],
];
export function samples(count = 10) {
  return trips
    .flatMap(([city, day, flight, old, area, far, limit, prior, hotel, other], i) =>
      [
        [
          "行程变更",
          day + "从" + city + "返程的航班改到几点了？",
          flight,
          old,
          "原定 " + old + " 从" + city + "返程。",
          "改签成功，新的起飞时间是 " + flight + "。",
        ],
        [
          "酒店偏好",
          "在" + city + "订酒店优先靠近哪里？",
          area,
          far,
          "之前住在" + far + "附近。",
          "这次请优先选" + area + "附近的酒店。",
        ],
        [
          "报销规则",
          city + "出差的住宿费每晚最多报销多少？",
          limit + " 元",
          prior + " 元",
          "旧标准是每晚 " + prior + " 元。",
          city + "的住宿标准已调整到每晚 " + limit + " 元。",
        ],
        [
          "跨会话回忆",
          "上次去" + city + "开会住在哪家酒店？",
          hotel,
          other,
          "备选酒店是" + other + "。",
          "上次在" + city + "开会，最后入住了" + hotel + "。",
        ],
      ].map(([category, query, ground_truth, wrong, before, after], j) => ({
        case_id: "FH-" + String(4 * i + j + 1).padStart(3, "0"),
        category,
        query,
        ground_truth,
        wrong,
        sessions: [[{ role: "user", content: before }], [{ role: "user", content: after }]],
      })),
    )
    .slice(0, count);
}
export function demoSamples(exp) {
  const ds = readDemoState().datasets.find((d) => d.id === exp.dataset_id);
  const split = ds?.splits.find((s) => s.name === exp.split_name);
  const pool = ds?.samples?.slice() || samples(32);
  // 仅模拟评测内的固定顺序，不保证与真实抽样算法相同。
  if (split?.seed != null) {
    let seed = Number(split.seed) >>> 0;
    for (let i = pool.length - 1; i > 0; i--) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      const j = seed % (i + 1);
      [pool[i], pool[j]] = [pool[j], pool[i]];
    }
  }
  return pool.slice(0, exp.runs[0]?.progress.total ?? 0);
}
function initial() {
  const datasets = [
    {
      id: "demo-fh-travel",
      name: "FH 差旅记忆评测",
      source_path: "travel.jsonl",
      total_cases: 32,
      field_mapping: Object.fromEntries(
        ["case_id", "query", "sessions", "ground_truth", "category"].map((key) => [key, "$." + key]),
      ),
      splits: [
        { name: "smoke-12", count: 12, seed: 42 },
        { name: "heldout-32", count: 32, seed: 2026 },
      ],
    },
  ];
  const systems = ["Mem0", "Memobase", "DMSA"].map((name, i) => ({
    id: "demo-" + name,
    name,
    version: "示例 v1",
    adapter_type: i === 2 ? "local_python" : "http_custom",
    connection: i === 2 ? { arm: "dmsa" } : { base_url: "https://example.invalid/" + name, headers: {} },
    default_params: { top_k: 5, concurrency: 2, ingest_wait_ms: 250 },
    demo_health: "preview_ready",
  }));
  const experiments = datasets[0].splits.map((split, i) => {
    const id = "preview-travel-0" + (i + 1);
    return {
      id,
      name: i ? "差旅记忆综合评测" : "差旅行程与偏好",
      dataset_id: datasets[0].id,
      dataset_name: datasets[0].name,
      split_name: split.name,
      status: "completed",
      created_at: new Date(Date.now() - 3600000 * (1 + 24 * i)).toISOString(),
      demo: true,
      evaluator_config: { judge: "exact_match" },
      runs: systems
        .slice(0, 2 + i)
        .map((system, j) => ({
          id: id + "-" + j,
          system_id: system.id,
          system_snapshot: system,
          status: "completed",
          elapsed_ms: (j + 3) * 1050,
          progress: { total: split.count, completed: split.count, failed: 0 },
        })),
    };
  });
  return { datasets, systems, experiments };
}
let state;
export function readDemoState() {
  if (!state) {
    try {
      state = JSON.parse(sessionStorage.getItem(KEY));
    } catch {}
    if (!state) writeDemoState(initial());
  }
  return state;
}
export function writeDemoState(data) {
  state = data;
  try {
    sessionStorage.setItem(KEY, JSON.stringify(data));
  } catch {}
}
export function demoResults(exp) {
  const list = exp.runs;
  const judge = !!(exp.evaluator_config?.judge || exp.evaluator_config?.judge_model);
  const cases = demoSamples(exp).map(({ wrong = "未找到相关记录", ...row }, i) => ({
    ...row,
    results: list.map((run, j) => {
      const status =
        i < run.progress.completed
          ? "success"
          : i < run.progress.completed + run.progress.failed
            ? "failed"
            : "pending";
      const good = (i * 7 + j * 3) % 13 >= 3 - (j % 3);
      return {
        system_id: run.system_id,
        status,
        ...(status === "success"
          ? {
              prediction: good ? row.ground_truth : wrong,
              retrieved_memories: [
                good
                  ? (row.sessions.at(-1)?.[0]?.content ?? row.sessions.at(-1) ?? row.ground_truth)
                  : "历史记录 · " + wrong,
              ],
              scores: { f1: good ? 1 : 0, judge: judge ? (good ? 1 : 0) : null },
              timing_ms: { search: 32 + ((i * 17) % 28) + j * 26 },
              judge_reason: judge ? (good ? "回答与参考答案一致。" : "回答与参考答案不符。") : undefined,
            }
          : {}),
      };
    }),
  }));
  const metrics = (category) =>
    list.map((run) => {
      const rows = cases
        .filter((x) => !category || x.category === category)
        .map((x) => x.results.find((r) => r.system_id === run.system_id));
      const valid = rows.filter((x) => x.status === "success");
      const times = valid.map((x) => x.timing_ms.search).sort((a, b) => a - b);
      const f1 = valid.length ? valid.reduce((n, x) => n + x.scores.f1, 0) / valid.length : null;
      return {
        category,
        system_id: run.system_id,
        name: run.system_snapshot.name,
        total: rows.length,
        completed: valid.length,
        failed: rows.filter((x) => x.status === "failed").length,
        f1,
        judge: judge ? f1 : null,
        p50_ms: times[Math.ceil(times.length * 0.5) - 1] ?? null,
        p95_ms: times[Math.ceil(times.length * 0.95) - 1] ?? null,
        tokens: null,
      };
    });
  return {
    cases,
    summary: metrics(null),
    groups: [...new Set(cases.map((x) => x.category))].flatMap(metrics),
  };
}
