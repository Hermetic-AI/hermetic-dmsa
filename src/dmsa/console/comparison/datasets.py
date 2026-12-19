"""按记录解析 JSON 数组及 JSONL，命名切片固定内容与顺序。"""

from __future__ import annotations

import json
import random
import sqlite3
from collections.abc import Iterator
from functools import lru_cache
from itertools import islice
from pathlib import Path
from typing import Any

import ijson  # type: ignore[import-untyped]
from jsonpath_ng.parser import parse

from dmsa.console.comparison.store import Json, Store, encode, one, uid
from dmsa.console.path_guard import relative_label, resolve_within
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError

FIELDS = ("case_id", "sessions", "query", "ground_truth", "category")


def required(value: Any) -> str:
    """校验必填字符串。"""
    if not isinstance(value, str) or not value.strip():
        raise ConsoleError("non-empty string required")
    return value.strip()


@lru_cache(maxsize=256)
def expression(path: str) -> Any:
    """缓存已校验的 JSONPath。"""
    try:
        return parse(path)
    except Exception as exc:
        raise ConsoleError("invalid JSONPath") from exc


def extract(obj: Any, path: str) -> Any:
    """数组通配符保持列表语义。"""
    matches = [it.value for it in expression(path).find(obj)]
    if len(matches) == 1 and "[*]" not in path:
        return matches[0]
    if not matches and "[*]" not in path:
        raise ConsoleError("JSONPath has no match")
    return matches


def locate(settings: ConsoleSettings, source: str) -> Path:
    """每次打开前重新解析允许目录与符号链接。"""
    for root in settings.allowed_dataset_roots():
        try:
            target = resolve_within(root, source)
            if target.suffix.lower() in {".jsonl", ".json"} and target.is_file():
                return target
        except (ConsoleError, OSError, ValueError):
            continue
    raise ConsoleError("expected JSON or JSONL inside an allowed dataset root")


def records(path: Path) -> Iterator[Any]:
    """JSONL 不越过当前行，JSON 仅保留当前数组元素与有限读缓冲。"""
    try:
        with path.open("rb") as stream:
            if path.suffix.lower() == ".jsonl":
                for line in stream:
                    if line.strip():
                        yield json.loads(line)
            else:
                if stream.read(3) != b"\xef\xbb\xbf":
                    stream.seek(0)
                while (first := stream.read(1)) and first.isspace():
                    pass
                if first not in (b"[", b"{"):
                    raise ConsoleError("expected JSON array or object")
                stream.seek(-1, 1)
                yield from ijson.items(
                    stream, "item" if first == b"[" else "", use_float=True, buf_size=4096
                )
    except (OSError, ValueError, ijson.JSONError, OverflowError) as exc:
        raise ConsoleError("cannot read dataset record") from exc


def normalize(obj: Any, mapping: Json) -> Json:
    """预览、导入和引用共用同一套字段解析。"""
    row = {}
    for key, path in mapping.items():
        try:
            row[key] = extract(obj, path)
        except (ConsoleError, TypeError, IndexError, KeyError) as exc:
            raise ConsoleError(f"无法读取 {key}，请检查字段路径。") from exc
    if not isinstance(row.get("sessions"), list):
        raise ConsoleError("sessions 需要对话数组。")
    if row.get("ground_truth") is None:
        raise ConsoleError("ground_truth 缺少参考答案。")
    for key in ("case_id", "category"):
        if type(row.get(key)) not in (str, int) or not str(row[key]).strip():
            raise ConsoleError(f"{key} 需要非空文本或整数。")
        row[key] = str(row[key]).strip()
    if not isinstance(row.get("query"), str) or not row["query"].strip():
        raise ConsoleError("query 需要非空问题。")
    if isinstance(obj, dict):
        for optional in ("context", "rubric"):
            if optional in obj:
                row[optional] = obj[optional]
    from dmsa.console.comparison.evidence import validate_labels

    validate_labels(row)
    encode(row)
    return row


def cases(path: Path, mapping: Json) -> Iterator[Json]:
    """按输入顺序标准化。"""
    for obj in records(path):
        yield normalize(obj, mapping)


def field_mapping(body: Json) -> Json:
    """补全并验证五个标准字段。"""
    mapping = body.get("field_mapping", {})
    if not isinstance(mapping, dict) or set(mapping) - set(FIELDS):
        raise ConsoleError("invalid field_mapping")
    mapping = {k: required(mapping.get(k, "$." + k)) for k in FIELDS}
    for p in mapping.values():
        expression(p)
    return mapping


def register(store: Store, settings: ConsoleSettings, body: Json) -> Json:
    """只验证路径与映射，不扫描全量输入。"""
    path = locate(settings, required(body.get("source_path", body.get("path"))))
    mapping = field_mapping(body)
    key = uid("ds")
    with store.open(True) as db:
        db.execute(
            "INSERT INTO datasets VALUES(?,?,?,?)",
            (key, required(body.get("name")), str(path), encode(mapping)),
        )
        return describe(db, settings, key)


def describe(db: sqlite3.Connection, settings: ConsoleSettings, key: str) -> Json:
    """返回安全路径标签和已冻结切片。"""
    ds = one(db, "SELECT * FROM datasets WHERE id=?", key)
    splits = [
        dict(r) for r in db.execute("SELECT name,count,seed FROM splits WHERE dataset_id=?", (key,))
    ]
    imported = ds["source"].startswith("import:")
    info = json.loads(ds["source"][7:]) if imported else {}
    return {
        **info,
        "id": key,
        "name": ds["name"],
        "storage": "import" if imported else "reference",
        "source_path": info["filename"]
        if imported
        else relative_label(settings.repo_root, Path(ds["source"])),
        "field_mapping": json.loads(ds["mapping"]),
        "splits": splits,
    }


def source(store: Store, settings: ConsoleSettings, key: str) -> Iterator[Json]:
    """导入副本从首个固定切片读取，路径引用每次重新校验。"""
    with store.open() as db:
        row = one(db, "SELECT source,mapping FROM datasets WHERE id=?", key)
        if row[0].startswith("import:"):
            sid = json.loads(row[0][7:])["import_split_id"]
            for sample in db.execute(
                "SELECT body FROM samples WHERE split_id=? ORDER BY position", (sid,)
            ):
                yield json.loads(sample[0])
            return
    yield from cases(locate(settings, row[0]), json.loads(row[1]))


def preview(store: Store, settings: ConsoleSettings, key: str, limit: int) -> Json:
    """只消费前十条样本。"""
    return {"items": list(islice(source(store, settings, key), max(0, min(limit, 10))))}


def split(store: Store, settings: ConsoleSettings, key: str, body: Json) -> Json:
    """以固定种子蓄水池抽样，临时表暂存，最后原子发布。"""
    name = required(body.get("name"))
    count = body.get("count")
    seed = body.get("seed", 42) if count is not None else None
    if count is not None and (
        type(count) is not int or count <= 0 or type(seed) is not int or abs(seed) >= 2**63
    ):
        raise ConsoleError("expected positive count and integer seed")
    rng = random.Random(seed)
    sid = uid("split")
    rows = source(store, settings, key)
    with store.open() as db:
        db.execute("CREATE TEMP TABLE pool(pos INTEGER PRIMARY KEY,cid,category,body)")
        n = 0
        for n, item in enumerate(rows, 1):
            pos = n - 1 if count is None or n <= count else rng.randrange(n)
            if count is None or pos < count:
                db.execute(
                    "INSERT OR REPLACE INTO pool VALUES(?,?,?,?)",
                    (pos, item["case_id"], item["category"], encode(item)),
                )
        if not n or (count and n < count):
            raise ConsoleError("not enough samples")
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("INSERT INTO splits VALUES(?,?,?,?,?)", (sid, key, name, count or n, seed))
            db.execute("INSERT INTO samples SELECT ?,* FROM pool ORDER BY pos", (sid,))
        except sqlite3.IntegrityError as exc:
            raise ConsoleError("duplicate split name or case_id") from exc
    return {"name": name, "count": count or n, "seed": seed}
