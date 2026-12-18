"""仅凭本目录已脱敏的逐题记录重算配对结果，不加载原题，不触发产品。"""

from __future__ import annotations

import json
from random import Random
from statistics import fmean

from guard import HERE, POLICY, Json, require, save, sha

CORE = "core_01_05"


def tally(values: list[int]) -> list[int]:
    """按改对、改错、未变统计。"""
    return [values.count(x) for x in (1, -1, 0)]


def paired(diffs: list[int], labels: list[str]) -> Json:
    """按题族配对，10000 次整族重采样，采用线性插值百分位。"""
    by_family = {
        name: [d for d, key in zip(diffs, labels, strict=True) if key == name]
        for name in dict.fromkeys(labels)
    }
    values = [fmean(seq) for seq in by_family.values()]
    dist: Json = {
        "pair_wlt": tally(diffs),
        "pair_delta": diffs,
        "family_pair_wlt": {k: tally(v) for k, v in by_family.items()},
        "family_wlt": tally([int(v > 0) - int(v < 0) for v in values]),
        "macro_delta": fmean(values),
        "ci95": None,
        "omit": None,
    }
    n = len(values)
    if n < 2:
        return dist
    rng = Random(20261216)
    samples = sorted(fmean(rng.choices(values, k=n)) for _ in range(10000))

    def percentile(p: float) -> float:
        at = p * (len(samples) - 1)
        index = int(at)
        return samples[index] + (samples[index + 1] - samples[index]) * (at - index)

    dist["ci95"] = [percentile(0.025), percentile(0.975)]
    dist["omit"] = {k: fmean(values[:i] + values[i + 1 :]) for i, k in enumerate(by_family)}
    return dist


def describe(layer: str) -> Json:
    """逐组核验分母、运行和完整性，再按同一题序与全关及核心配对。"""
    data = json.loads((HERE / (layer + ".json")).read_bytes())
    labels = data["family"]
    arms = data["arms"]
    require(data["official_score"] is None and list(arms) == list(POLICY), "配置变化")
    require(data["pairs"] == len(labels), "对数不一致")
    report: Json = {}
    for name, r in arms.items():
        require(r["comparable"] and r["policy"] == POLICY[name], "含不可比的组，停止")
        bits = r["pair_pass"]
        require(len(bits) == len(labels) and all(v in (0, 1) for v in bits), "配对缺失")
        require(r["metrics"]["paired_both_correct_rate"][:2] == [sum(bits), len(bits)], "题数有误")
        require(
            r["recomputed_metrics"] == len(r["metrics"]) and r["recomputed_verdicts"] == len(bits),
            "复核数量不符",
        )
        by_type: Json = {}
        for field in ("family", "language"):
            if field not in data:
                continue
            keys = data[field]
            by_type[field] = {
                label: [
                    sum(x for x, k in zip(bits, keys, strict=True) if k == label),
                    keys.count(label),
                ]
                for label in dict.fromkeys(keys)
            }
        core = arms[CORE]
        core_chars = core["metrics"]["context_chars_per_search"][0]
        chars = r["metrics"]["context_chars_per_search"][0]
        result = {
            "pass": sum(bits),
            "denominator": len(bits),
            "macro": fmean(a / b for a, b in by_type["family"].values()),
            **by_type,
            "chars_saved_vs_core": 1 - chars / core_chars if core_chars else None,
        }
        for key in ("baseline", CORE):
            ref = arms[key]
            diff = [a - b for a, b in zip(bits, ref["pair_pass"], strict=True)]
            changed = sum(
                a != b for a, b in zip(r["response_digest"], ref["response_digest"], strict=True)
            )
            result["vs_" + key] = {"changed_searches": changed, **paired(diff, labels)}
        report[name] = result
    return report


def main() -> None:
    """核对归档文件，首次生成结果，后续仅离线校验。"""
    done = json.loads((HERE / "closed.json").read_bytes())
    for name, tag in done["files"].items():
        require(sha(HERE / name) == tag, "归档摘要不符")
    claim = json.loads((HERE / "claimed.json").read_bytes())
    recovery = json.loads((HERE / "resumed.json").read_bytes())
    for name, tag in {**claim["code"], "resume.py": recovery["script_sha256"]}.items():
        require(sha(HERE / name) == tag, "执行脚本摘要不符")
    result = {
        "official_score": None,
        "closed_sha256": sha(HERE / "closed.json"),
        "seed": describe("seed"),
        "loan": describe("loan"),
    }
    destination = HERE / "summary.json"
    if destination.exists():
        require(json.loads(destination.read_bytes()) == result, "重算有差异")
    else:
        save(destination.name, result)


if __name__ == "__main__":
    main()
