"""横评导入：只保留标准化题目，使用 SQLite 事务发布不可变全量切片。"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from itertools import islice
from typing import Any

from dmsa.console.comparison import datasets
from dmsa.console.comparison.store import Json, Store, encode, uid
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError

MAX_FILE = 32 * 1024 * 1024
MAX_REQUEST = 2 * MAX_FILE + 65536
STANDARD = {key: "$." + key for key in datasets.FIELDS}


def _records(text: str, lines: bool) -> Iterator[tuple[int, Any]]:
    """保留 JSONL 物理行号或 JSON 数组序号。"""
    try:
        if lines:
            for i, line in enumerate(io.StringIO(text), 1):
                if line.strip():
                    yield i, json.loads(line)
        else:
            data = json.loads(text)
            yield from enumerate(data if isinstance(data, list) else [data], 1)
    except json.JSONDecodeError as exc:
        line_no = i if lines else exc.lineno
        raise ConsoleError(f"第 {line_no} 行第 {exc.colno} 列 JSON 格式错误。") from exc


def _fh(arc: Json, part: str, info: Json) -> Iterator[Json]:
    """将可答探针展开为独立题。历史只取消息正文，关键词按同时满足处理。"""
    if not isinstance(arc.get("turns"), list) or not isinstance(arc.get("probes"), list):
        raise ConsoleError("FH 需要含 turns 和 probes 数组的 arcs.jsonl。")
    if part != "all" and arc.get("split") != part:
        info["other_split"] += 1
        return
    if not arc["probes"]:
        info["no_probe"] += 1
        return
    history = []
    for turn in arc["turns"]:
        if not isinstance(turn, dict):
            raise ConsoleError("turns 中每一轮都需要是对象。")
        for role in ("user", "assistant"):
            if value := turn.get(role):
                history.append({"role": role, "content": datasets.required(value)})
    for index, probe in enumerate(arc["probes"], 1):
        if not isinstance(probe, dict):
            raise ConsoleError("probes 中每道题都需要是对象。")
        answer = probe.get("expected_answer")
        if answer in (None, "", []):
            words = probe.get("expected_reply_contains")
            if not words:
                info["no_answer"] += 1
                continue
            if not isinstance(words, list):
                raise ConsoleError("expected_reply_contains 需要关键词数组。")
            answer = "、".join(datasets.required(w) for w in words)
            info["keyword_cases"] += 1
        yield {
            "case_id": f"{datasets.required(arc.get('arc_id'))}/{probe.get('probe_id', index)}",
            "sessions": [history] if history else [],
            "query": probe.get("query"),
            "ground_truth": answer,
            "category": arc.get("scenario") or probe.get("question_type") or "general",
        }


def _validate(row: Json) -> None:
    """避免无参考答案或无效历史混入横评切片。"""
    gold = row["ground_truth"]
    answers = gold if isinstance(gold, list) else [gold]
    if not answers or any(
        type(a) not in (str, int, float, bool) or not str(a).strip() for a in answers
    ):
        raise ConsoleError("ground_truth 需要有效的参考答案或备选答案列表。")
    for session in row["sessions"]:
        if isinstance(session, dict):
            session = session.get("turns", session.get("messages", session))
        for turn in session if isinstance(session, list) else [session]:
            if isinstance(turn, dict):
                turn = turn.get("content")
            if not isinstance(turn, str) or not turn.strip():
                raise ConsoleError("sessions 需要文字或含 content 正文的消息。")


def _convert(body: Json, mapping: Json, info: Json) -> Iterator[Json]:
    """校验全部样本，返回可定位的错误，不回显原文。"""
    text = body.get("content")
    if not isinstance(text, str):
        raise ConsoleError("请提供 UTF-8 文件内容。")
    if len(text.encode("utf-8")) > MAX_FILE:
        raise ConsoleError("文件超过 32 MiB，请拆分或使用路径引用。")
    ids: set[str] = set()
    size = 0
    fh = info["format"] == "fh"
    for n, obj in _records(
        text.removeprefix("\ufeff"), info["filename"].lower().endswith(".jsonl")
    ):
        info["records"] += 1
        try:
            if not isinstance(obj, dict):
                raise ConsoleError("每条记录应是 JSON 对象。")
            rows = _fh(obj, info["part"], info) if fh else iter([obj])
            for item in rows:
                row = datasets.normalize(item, mapping)
                _validate(row)
                if row["case_id"] in ids:
                    raise ConsoleError("题号 case_id 重复，请为每题设置唯一编号。")
                ids.add(row["case_id"])
                size += len(encode(row).encode("utf-8"))
                if size > MAX_REQUEST:
                    raise ConsoleError("展开后数据过大，请分批导入。")
                info["total_cases"] += 1
                yield row
        except ConsoleError as exc:
            unit = "行" if info["filename"].lower().endswith(".jsonl") else "条"
            raise ConsoleError(f"第 {n} {unit} · {exc.message}") from exc
    if not ids:
        raise ConsoleError("没有可导入的题。请检查文件、分组和参考答案。")


def _process(store: Store, settings: ConsoleSettings, body: Json, save: bool) -> Json:
    """先验证再提交，预检只返回前三条及全量统计。"""
    if "source_path" in body:
        if save or "content" in body or body.get("format") == "fh":
            raise ConsoleError("路径引用仅支持标准映射。FH 原始文件请用导入副本。")
        path = datasets.locate(settings, datasets.required(body["source_path"]))
        sample = list(islice(datasets.cases(path, datasets.field_mapping(body)), 3))
        if not sample:
            raise ConsoleError("文件为空。")
        return {"items": sample}
    filename = datasets.required(body.get("filename"))
    if not filename.lower().endswith((".json", ".jsonl")) or any(c in filename for c in "/\\:\0"):
        raise ConsoleError("请选择 JSON 或 JSONL 文件。")
    fmt = body.get("format", "mapped")
    part = body.get("part", "all")
    if fmt not in ("mapped", "fh") or part not in ("all", "train", "dev", "test"):
        raise ConsoleError("格式或分组无效。")
    mapping = STANDARD if fmt == "fh" else datasets.field_mapping(body)
    info: Json = {
        "filename": filename,
        "format": fmt,
        "part": part,
        "no_probe": 0,
        "no_answer": 0,
        "keyword_cases": 0,
        "other_split": 0,
        "records": 0,
        "total_cases": 0,
    }
    rows = _convert(body, mapping, info)
    if not save:
        preview: list[Json] = []
        for row in rows:
            if len(preview) < 3:
                preview.append(row)
        return {**info, "items": preview}
    name = datasets.required(body.get("name"))
    key, sid = uid("ds"), uid("split")
    info["import_split_id"] = sid
    with store.open() as db:
        db.execute("CREATE TEMP TABLE incoming(pos INTEGER PRIMARY KEY,cid,category,body)")
        db.executemany(
            "INSERT INTO incoming VALUES(?,?,?,?)",
            ((i, r["case_id"], r["category"], encode(r)) for i, r in enumerate(rows)),
        )
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO datasets VALUES(?,?,?,?)",
            (key, name, "import:" + encode(info), encode(mapping)),
        )
        db.execute(
            "INSERT INTO splits VALUES(?,?,?,?,NULL)", (sid, key, "导入全量", info["total_cases"])
        )
        db.execute("INSERT INTO samples SELECT ?,* FROM incoming ORDER BY pos", (sid,))
        return datasets.describe(db, settings, key)


def process(store: Store, settings: ConsoleSettings, body: Json, save: bool) -> Json:
    """将非法编码、超大数字和嵌套过深统一转成可读错误。"""
    try:
        return _process(store, settings, body, save)
    except (RecursionError, ValueError, OverflowError) as exc:
        raise ConsoleError("请检查 UTF-8 编码、数值和嵌套深度。") from exc
