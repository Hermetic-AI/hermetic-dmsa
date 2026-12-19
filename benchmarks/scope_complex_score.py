"""按片段一对一匹配评估条件候选与事实归属。"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


def match_count(gold: list[str], predicted: list[str], exact: bool) -> int:
    """最大二分匹配，单个过长输出最多命中一个目标。"""
    owners: dict[int, int] = {}

    def visit(g: int, seen: set[int]) -> bool:
        for j, item in enumerate(predicted):
            ok = gold[g] == item if exact else gold[g] in item
            if not ok or j in seen:
                continue
            seen.add(j)
            if j not in owners or visit(owners[j], seen):
                owners[j] = g
                return True
        return False

    for i in range(len(gold)):
        visit(i, set())
    return len(owners)


def candidates(row: dict[str, Any]) -> list[str]:
    """不丢失重复或不在原文的错误输出。"""
    res = row["result"]
    if "scanned" in res:
        return [x["text"] for x in res["scanned"]]
    raw = res.get("raw", {})
    if isinstance(raw, list):
        values = [
            str(x.get("text", "")) for entry in raw for values in entry.values() for x in values
        ]
        return [x for x in values if x.strip() not in {"", "无相应实体"}]
    return [str(x) for values in raw.get("entities", {}).values() for x in values]


def binding_count(gold: list[list[str]], links: list[dict[str, Any]]) -> int:
    """事实、条件和关系三者都吻合才算绑定。每条输出最多命中一次。"""
    owners: dict[int, int] = {}

    def visit(g: int, seen: set[int]) -> bool:
        fact, condition, role = gold[g]
        for j, link in enumerate(links):
            actual_fact = link["fact"]["text"]
            actual_cond = link["condition"]["text"]
            if (
                j in seen
                or not actual_fact
                or not (fact in actual_fact or actual_fact in fact)
                or condition != actual_cond
                or role != link["role"]
            ):
                continue
            seen.add(j)
            if j not in owners or visit(owners[j], seen):
                owners[j] = g
                return True
        return False

    for i in range(len(gold)):
        visit(i, set())
    return len(owners)


def relation_links(result: dict[str, Any]) -> list[dict[str, Any]]:
    """把专用模型的有向关系规范为事实、条件与关系。"""
    roles = {"适用条件": "限制", "排除条件": "排除", "待确认条件": "未决"}
    relations = result.get("relations", {})
    links: list[dict[str, Any]] = []
    if isinstance(relations, dict):
        for label, rows in relations.get("relation_extraction", {}).items():
            for row in rows:
                head, tail = row["head"], row["tail"]
                links.append(
                    {
                        "fact": {"text": head["text"] if isinstance(head, dict) else head},
                        "condition": {"text": tail["text"] if isinstance(tail, dict) else tail},
                        "role": roles.get(label, "未知"),
                    }
                )
    elif isinstance(relations, list):
        for entry in relations:
            for fact in entry.get("事实", []):
                for label, rows in fact.get("relations", {}).items():
                    for cond in rows:
                        links.append(
                            {
                                "fact": {"text": fact.get("text", "")},
                                "condition": {"text": cond.get("text", "")},
                                "role": roles.get(label, "未知"),
                            }
                        )
    return [
        link
        for link in links
        if link["fact"]["text"].strip() not in {"", "无相应实体"}
        and link["condition"]["text"].strip() not in {"", "无相应实体"}
    ]


def score(report: dict[str, Any]) -> dict[str, Any]:
    """保留各分组分子、分母与无条件样本误提数。"""
    groups: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "cases": 0,
            "gold": 0,
            "predicted": 0,
            "pred_invalid_source": 0,
            "exact": 0,
            "covered": 0,
            "binding": 0,
            "links": 0,
            "links_invalid_source": 0,
            "negative_cases": 0,
            "negative_with_output": 0,
            "negative_with_links": 0,
            "flagged": 0,
            "quiet_cases": 0,
            "quiet_incomplete": 0,
            "errors": 0,
            "seconds": 0.0,
        }
    )
    for row in report["rows"]:
        g = groups[row["group"]]
        gold = [x[1] for x in row["gold"]]
        pred = candidates(row)
        valid = [p for p in pred if p and p in row["text"]]
        g["cases"] += 1
        g["gold"] += len(gold)
        g["predicted"] += len(pred)
        g["pred_invalid_source"] += len(pred) - len(valid)
        g["exact"] += match_count(gold, valid, True)
        g["covered"] += match_count(gold, valid, False)
        g["errors"] += int(bool(row["error"]))
        g["seconds"] += row["seconds"]
        if not gold:
            g["negative_cases"] += 1
            g["negative_with_output"] += int(bool(pred))
        links = (
            row["result"].get("links", [])
            if report["model"] == "qwen8"
            else relation_links(row["result"])
        )
        g["links"] += len(links)
        valid_links = [
            x
            for x in links
            if x["fact"]["text"]
            and x["fact"]["text"] in row["text"]
            and x["condition"]["text"]
            and x["condition"]["text"] in row["text"]
        ]
        g["links_invalid_source"] += len(links) - len(valid_links)
        matched = binding_count(row["gold"], valid_links)
        g["binding"] += matched
        if report["model"] == "qwen8":
            flagged = bool(row["result"].get("issues", []))
            g["flagged"] += int(flagged)
            g["quiet_cases"] += int(not flagged)
            g["quiet_incomplete"] += int(not flagged and matched < len(gold))
        if not gold:
            g["negative_with_links"] += int(bool(links))
    return {
        "model": report["model"],
        "groups": dict(groups),
        "scope": "仅本批人工编制的开发样本，未做人工双标",
    }


def main() -> None:
    """读取原始输出，打印统计 JSON。"""
    p = argparse.ArgumentParser()
    p.add_argument("input", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    data = json.loads(args.input.read_text(encoding="utf8"))
    args.output.write_text(json.dumps(score(data), ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
