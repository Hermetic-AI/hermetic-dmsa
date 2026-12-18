"""只读复核 D 轮归档，复用 B 轮测法并列出所有配置的非空错答点。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from empty_points import HERE, KEYS, Json, Points, count, points, read, sha, verified
from risks import audit, render

ARMS = ("baseline", "core_01_05", "core_02", "core_03", "core_04", "full")
VERSIONS = ("old", "new")
B_DIGEST = "8981d45d43983b9bb15c213e9b04b66c9a4ee9eb258fdf095f14074013e8efd8"


def eligible(source: Points) -> set[tuple[str, ...]]:
    """筛选原本正确且有必要组的检索点。"""
    return {k for k, p in source.items() if p["required_total"] > 0 and p["verdict"] == "pass"}


def failures(source: Points, candidate: Points) -> Json:
    """复算 B 轮指标，另统计原本允许空档的检索点非空错答。"""
    result = count(source, candidate)
    correct = retained = wrong = empty_allowed = 0
    details = []
    for k in sorted(source):
        ref, alt = source[k], candidate[k]
        assert ref["allow_empty"] == alt["allow_empty"]
        if ref["verdict"] not in ("pass", "empty_allowed"):
            continue
        correct += 1
        assert (ref["verdict"] == "pass") == (ref["required_total"] > 0)
        if alt["verdict"] in ("pass", "empty_allowed"):
            retained += 1
            continue
        assert alt["verdict"] == "fail"
        if alt["empty"]:
            assert not ref["empty"]
            label = "became_empty"
        else:
            wrong += 1
            label = "wrong_nonempty"
            if ref["verdict"] == "empty_allowed":
                assert ref["empty"]
                empty_allowed += 1
                label = "empty_allowed_to_wrong_nonempty"
        details.append(
            {
                **dict(zip(KEYS, k, strict=True)),
                "change": label,
                "request_digest": ref["request_digest"],
                "before": ref["verdict"],
                "after": alt["verdict"],
                "before_hits": ref["hit_count"],
                "after_hits": alt["hit_count"],
                "reasons": alt["reasons"],
            }
        )
    assert result["eligible"] == len(eligible(source))
    assert wrong == result["wrong_nonempty"] + empty_allowed
    assert len(details) == result["became_empty"] + wrong
    assert retained + len(details) == correct
    return {
        **result,
        "all_correct": correct,
        "all_wrong_nonempty": wrong,
        "empty_allowed_to_wrong_nonempty": empty_allowed,
        "all_still_correct": retained,
        "regressions": details,
    }


def analyze(path: Path, smoke: bool) -> Json:
    """核验旧协议、主复算与全部配置，配对统计两版自身核心及共同正确点。"""
    assert sha(HERE / "registration-b.json") == B_DIGEST
    registration = HERE / "registration-d.json"
    assert read(registration) == {
        name: sha(HERE / name) for name in ("protocol-d.md", "point_changes.py", "risks.py")
    }
    if not smoke:
        approval = read(HERE.parent / "approval.json")
        assert approval["supplement_registration"] == B_DIGEST
        assert approval["extra_registration"] == sha(registration)
    result = verified(path, smoke)
    by_job = {job: points(path, job, result) for job in result["arms"]}
    cores = {v: by_job[f"{v}_core_01_05"] for v in VERSIONS}
    common = eligible(cores["old"]) & eligible(cores["new"])
    for k in common:
        assert cores["old"][k]["request_digest"] == cores["new"][k]["request_digest"]
    normal: Json = {}
    matched: Json = {}
    for version, core in cores.items():
        subset = {k: p for k, p in core.items() if k in common}
        for arm in ARMS:
            job = f"{version}_{arm}"
            alt = by_job[job]
            normal[job] = failures(core, alt)
            matched[job] = failures(subset, {k: p for k, p in alt.items() if k in common})
            if arm == "core_01_05":
                assert not normal[job]["regressions"]
    assert normal.keys() == by_job.keys()
    cross = {arm: failures(by_job[f"old_{arm}"], by_job[f"new_{arm}"]) for arm in ARMS}
    for version in VERSIONS:
        cross[version + "_full_vs_core"] = normal[f"{version}_full"]
    return {
        "official_score": None,
        "smoke": smoke,
        "registration_sha256": sha(registration),
        "original_registration_sha256": B_DIGEST,
        "results_sha256": sha(path / "results.json"),
        "direct": cross,
        "risk": audit(by_job, result, common, ARMS),
        "comparisons": normal,
        "common_eligible": len(common),
        "common_comparisons": matched,
    }


def table(groups: Json) -> list[str]:
    """把需证据与含允许空档两个分母分栏呈现。"""
    rows = [
        "| 配置 | 需证据 | 变空 | 变空率 | 非空错答 | 仍正确 | 全部正确点 | "
        "其中改为非空错答 | 其中原本正确空档 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, d in groups.items():
        rate = f"{d['rate']:.2%}" if d["rate"] is not None else "未测"
        rows.append(
            f"| {name} | {d['eligible']} | {d['became_empty']} | {rate} | "
            f"{d['wrong_nonempty']} | {d['still_correct']} | {d['all_correct']} | "
            f"{d['all_wrong_nonempty']} | {d['empty_allowed_to_wrong_nonempty']} |"
        )
    return rows


def report(data: Json) -> str:
    """输出补充报告，逐点依据可由编号回查压缩归档。"""
    label = "公开 V2 预演" if data["smoke"] else "D 轮独立验收"
    lines = [
        f"# {label} · 核心正确检索点的变化",
        "",
        "每版均以自身核心 01+05 为参照。前五项数字仅看原本答对且需必要证据的点。"
        "最后三列把允许空档且原本答对的点也算入，最后一列是倒数第二列的子集。"
        "单个点答对就计入相应分母，无需整对答对。",
        "",
        "## 同版核心原本答对的点",
        "",
        *table(data["comparisons"]),
        "",
        "## 两版核心都答对且需要证据的共同检索点",
        "",
        f"两个版本交集为 {data['common_eligible']} 个点。这是条件子集，单列以核对组成差异。",
        "",
        *table(data["common_comparisons"]),
        "",
        "## 直接对照",
        "",
        "前六行以同配置旧版为参照，末两行为各版全开相对本版核心。",
        "",
        *table(data["direct"]),
        *render(data["risk"]),
        "",
        "逐点变化与失败原因见 [empty.json](empty.json)。"
        "变空只表示实际交付空数组，不能据此推断候选是否被删除。"
        "同一题在不同配置下回放，样本数不累加。不同批题不可直接相减。"
        "本地代理指标，official_score: null。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    """首次生成独立结果，后续仅允许只读校验。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_dir", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("禁止跳过校验")
    data = analyze(args.archive_dir.resolve(), args.smoke)
    files = {"empty.json": json.dumps(data, ensure_ascii=False, indent=2) + "\n"}
    files["empty.md"] = report(data)
    for name, text in files.items():
        output = args.output / name
        if args.verify:
            assert output.read_text("utf8") == text
        else:
            with output.open("x", encoding="utf8", newline="\n") as stream:
                stream.write(text)


if __name__ == "__main__":
    main()
