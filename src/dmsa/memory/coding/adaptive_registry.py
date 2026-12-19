"""按事件重建某一版定义、别名和记录归属。"""

from __future__ import annotations

import math
from difflib import SequenceMatcher
from typing import Any

from dmsa.memory.coding.adaptive_values import normalize
from dmsa.memory.coding.models import CodingMemoryValidationError as Invalid
from dmsa.memory.coding.models import Embedder
from dmsa.memory.coding.recall import cosine

Row = dict[str, Any]
SIGNATURE = ("role", "kind", "unit")
CONCEPT = (*SIGNATURE, "name", "meaning")


class Registry:
    """派生视图只存在于单次操作中，历史事件保持不变。"""

    def __init__(self) -> None:
        """从尚无定义和事件的空视图开始。"""
        self.version = 0
        self.rows: dict[str, Row] = {}
        self.fields: dict[str, Row] = {}
        self.bindings: dict[str, str] = {}
        self.retired: set[str] = set()

    def apply(self, version: int, event: Row) -> None:
        """按原始发布顺序重放。"""
        self.version = version
        if event["action"] == "discover":
            for row in event["rows"]:
                self.rows[row["id"]] = row
        elif event["action"] == "blocked":
            return
        elif event["action"] == "reject":
            self.rows.pop(event["candidate"])
            self.bindings.pop(event["candidate"], None)
        elif event["action"] == "retire":
            self.retired.add(event["field"])
        else:
            cid = event["candidate"]
            field = event["field"]
            if event["action"] == "create":
                self.fields[field] = {k: self.rows[cid][k] for k in CONCEPT}
                self.fields[field]["created"] = version
            self.bindings[cid] = field

    def active(self, field: str) -> Row:
        """关闭的定义只允许历史回看。"""
        if field not in self.fields or field in self.retired:
            raise Invalid("unknown or retired field")
        return self.fields[field]

    def candidate(self, cid: str) -> Row:
        """拒绝其他作用域的候选编号。"""
        if cid not in self.rows:
            raise Invalid("unknown candidate")
        return self.rows[cid]

    def evidence(self, field: str) -> list[Row]:
        """按当前绑定列出证据，拆分时解除错误别名。"""
        return [self.rows[c] for c, f in self.bindings.items() if f == field]

    def compare(self, cid: str, field: str) -> Row:
        """独立比较定义和同一观测对象上的单值冲突。"""
        row = self.candidate(cid)
        definition = self.active(field)
        evidence = self.evidence(field)
        names = {definition["name"], *(r["name"] for r in evidence)}
        conflict = [k for k in SIGNATURE if row[k] != definition[k]]
        witness = None
        for old in evidence:
            if conflict or old["subject"] != row["subject"] or old["id"] == cid:
                continue
            if (
                old["state"] == "bound"
                and row["state"] == "bound"
                and (
                    old["op"] != row["op"]
                    or normalize(row["kind"], old["value"]) != normalize(row["kind"], row["value"])
                )
            ):
                witness = {
                    "previous": old["id"],
                    "candidate": cid,
                    "values": [old["value"], row["value"]],
                }
                break
        exact = any(all(r[k] == row[k] for k in CONCEPT) for r in [definition, *evidence])
        score = max(SequenceMatcher(None, row["name"], n).ratio() for n in names)
        return {
            "field": field,
            "definition": definition,
            "aliases": sorted(names - {definition["name"]}),
            "exact": exact,
            "similarity": score,
            "incompatible": conflict,
            "counterexample": witness,
        }

    def suggest(self, cid: str, embedder: Embedder | None = None) -> Row:
        """近似名称只排序，未核准的语义不作为身份判断。"""
        row = self.candidate(cid)
        options = [self.compare(cid, f) for f in self.fields if f not in self.retired]
        if options and embedder is not None:
            records = [row, *(item["definition"] for item in options)]
            texts = [f"{r['name']} {r['meaning']}" for r in records]
            vectors = [tuple(v) for v in embedder.embed_batch(texts)]
            if len(vectors) != len(texts) or any(
                len(v) != embedder.dimension or not math.isfinite(math.hypot(*v)) or not any(v)
                for v in vectors
            ):
                raise Invalid("invalid definition embeddings")
            for item, vector in zip(options, vectors[1:], strict=True):
                item["semantic"] = cosine(vectors[0], vector)
        options.sort(
            key=lambda x: (
                x["exact"],
                not x["incompatible"],
                x["similarity"] == 1,
                x.get("semantic", 0),
                x["similarity"],
            ),
            reverse=True,
        )
        exact = [x for x in options if x["exact"]]
        action = "review" if options else "create"
        if len(exact) == 1 and not exact[0]["counterexample"]:
            action = "reuse"
        return {
            "version": self.version,
            "candidate": row,
            "action": action,
            "bound": self.bindings.get(cid),
            "options": options,
        }
