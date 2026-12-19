// node --test tools/frontend_dataset_test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { directory, records, verifyFolder } from "../src/dmsa/console/static/js/views/dataset-files.js";
import { groups, infer, prepare } from "../src/dmsa/console/static/js/views/dataset-formats.js";

async function preview(data, folder) {
  const rows = records(data.content, data.filename);
  const config = { ...infer(rows), part: data.part };
  const bundle = folder ? await verifyFolder(folder, data.filename, rows, config) : null;
  return { ...prepare(rows, config, data.filename).summary, bundle };
}

function file(path, content) {
  const blob = new Blob([typeof content === "string" ? content : JSON.stringify(content)]);
  return Object.assign(blob, { name: path.split("/").pop(), webkitRelativePath: "version/" + path });
}

function fixture() {
  const rows = Array.from({ length: 6 }, (_, i) => ({
    arc_id: "arc-" + i,
    split: i === 5 ? "test" : "dev",
    subject_id: "u" + i,
    turns: [{ user: "靠窗", gold_writes: ["hidden"] }],
    probes: i === 0 ? [] : [{ query: "选座", expected_reply_contains: i === 1 ? [] : ["靠窗"] }],
  }));
  const content = rows.map((row) => JSON.stringify(row)).join("\n");
  const manifest = {
    version: "1",
    counts: { arcs: 6, probes: 5, split_arcs: { dev: 5, test: 1 } },
    arcs_sha256: createHash("sha256").update(content).digest("hex"),
  };
  const folder = directory([
    file("manifest.json", manifest),
    file("arcs.jsonl", content),
    file("schema/arc.schema.json", { required: ["arc_id", "probes"] }),
    file("reports/data_quality.json", { dataset_version: "1", review_queue: { pending: 4 } }),
    ...["dev", "test"].map((split) =>
      file(
        "splits/" + split + ".jsonl",
        rows
          .filter((x) => x.split === split)
          .map(({ arc_id, subject_id }) => JSON.stringify({ arc_id, subject_id, split }))
          .join("\n"),
      ),
    ),
  ]);
  return { data: { filename: "arcs.jsonl", part: "dev", content }, folder };
}

test("原始文件扫描到后续有答案的题，前三行并非前三题", async () => {
  const { data } = fixture();
  const r = await preview({ ...data, part: "" });
  assert.equal(r.total_cases, 4);
  assert.equal(r.items.length, 3);
  assert.equal(r.items[0].case_id, "arc-2/1");
  assert.ok(!JSON.stringify(r).includes("hidden"));
  assert.equal(r.no_answer, 1);
  assert.equal(r.no_probe, 1);
  await assert.rejects(preview({ ...data, content: data.content + "\n{" }), /第 7 行/);
});

test("文件夹按清单、题号、分组和必填字段核对，展示复核进度", async () => {
  const { data, folder } = fixture();
  const result = await preview(data, folder);
  assert.equal(result.total_cases, 3);
  assert.equal(result.other_split, 1);
  assert.match(result.bundle.lines.join(" "), /待人工复核 4/);
  assert.equal(directory([file("anything.json", "{}")]).initial, "anything.json");
  for (const [path, value, expected] of [
    ["arcs.jsonl", "changed", /指纹/],
    ["manifest.json", { version: "1", counts: { arcs: 8 } }, /记录数.*不一致/],
    ["schema/arc.schema.json", { required: ["missing"] }, /缺少字段/],
    ["splits/dev.jsonl", { arc_id: "arc-5" }, /分组或用户/],
    ["splits/test.jsonl", null, /不完整/],
  ]) {
    const bad = { ...folder, paths: new Map(folder.paths) };
    if (value === null) bad.paths.delete(path);
    else bad.paths.set(path, file(path, value));
    await assert.rejects(preview(data, bad), expected);
  }
});

test("任意文件名、没有清单的文件夹和含多份数据的目录", async () => {
  const data = {
    filename: "reading-list.json",
    content: JSON.stringify([
      {
        id: "book",
        messages: ["novel"],
        questions: [
          { question: "author", answer: "A" },
          { question: "genre", answer: "B" },
        ],
      },
    ]),
  };
  const folder = directory([file(data.filename, data.content), file("batch.jsonl", "{}")]);
  assert.equal(folder.initial, "");
  const r = await preview(data, folder);
  assert.equal(r.total_cases, 2);
  assert.equal(r.items[1].case_id, "book/2");
  assert.equal(r.bundle.verified, false);
});
test("按数据发现分组，支持自定义映射与单题记录", () => {
  const rows = [
    { id: 1, partition: "east", history: ["7"], question: "number?", answer: 7 },
    { id: 2, partition: "west", history: ["8"], question: "number?", answer: 8 },
  ];
  const config = infer(rows);
  assert.equal(config.nested, false);
  assert.deepEqual(groups(rows, config.paths.split), ["east", "west"]);
  const out = prepare(rows, { ...config, part: "west" }, "dataset.jsonl");
  assert.equal(out.summary.total_cases, 1);
  assert.equal(JSON.parse(out.data.content).ground_truth, 8);
  assert.equal(out.data.content.includes("east"), false);
  const other = [{ uuid: "r1", dialogue: ["text"], quiz: [{ ask: "Q", solution: "A" }] }];
  const paths = {
    case_id: "$.uuid",
    sessions: "$.dialogue",
    questions: "$.quiz",
    query: "$.ask",
    ground_truth: "$.solution",
  };
  assert.equal(prepare(other, { nested: true, paths }, "x.json").summary.items[0].ground_truth, "A");
});
test("单题标准格式与已展开的别名字段可直接导入", () => {
  for (const row of [
    { case_id: "1", sessions: [], query: "q", ground_truth: "a", category: "x" },
    { question_id: "1", haystack_sessions: [], question: "q", answer: "a", question_type: "x" },
    { sample_id: "1", conversation: [], question: "q", answer: "a", category: "x" },
  ]) {
    const result = prepare([row], infer([row]), "set.json");
    assert.equal(result.summary.items[0].ground_truth, "a");
    assert.equal(result.summary.items[0].case_id, "1");
  }
});
