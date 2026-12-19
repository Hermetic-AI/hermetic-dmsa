"""横评策略白名单。注册和启动用同一份契约，不接受服务地址或 Python 对象。"""

from __future__ import annotations

from typing import Any

from dmsa.config import load_switches
from dmsa.console.comparison.store import Json
from dmsa.errors import ConfigError, ConsoleError

FEATURES = ("scope_revision", "support_state", "recheck", "evidence_sets", "source_span")
OPTIONS = {
    "lexical": ("cjk23", "legacy", "cjk23-protect", "cjk23-joint"),
    "embedding": ("off", "nomic", "nomic-prefix", "qwen3-06b", "qwen3-onnx"),
    "fusion": ("off", "weighted_rrf"),
    "reranker": ("off", "qwen3-8b", "qwen3-8b-pre", "qwen3-8b-check", "qwen3-8b-direct"),
    "extraction": ("raw", "rules", "llm", "cascade", "none", "oracle"),
    "rsi": ("off", "shadow"),
}
SCORE = "evidence-2"
CONDITIONS = {
    "semantic_conditions": ("off", "scan"),
    "adaptive_schema": (
        "off",
        "shadow",
        "rank",
        "aware",
        "recall",
        "revision",
        "semantic",
        "compiled",
        "verified",
        "domain",
        "layers",
    ),
    "domain_revision": ("off", "proposal"),
}


def profile(raw: Any) -> Json:
    """展开省略的参数，拒绝矛盾的组合，规避貌似开启却无效的设置。"""
    if not isinstance(raw, dict) or set(raw) - {*OPTIONS, *CONDITIONS, "features", "version"}:
        raise ConsoleError("invalid retrieval options")
    if raw.get("version", 2) != 2:
        raise ConsoleError("unknown retrieval version")
    flags = raw.get("features", {})
    if not isinstance(flags, dict) or set(flags) - set(FEATURES):
        raise ConsoleError("invalid feature switches")
    features = {k: flags.get(k, int(i < 2)) for i, k in enumerate(FEATURES)}
    if any(type(n) is not int or n not in (0, 1, 2) for n in features.values()):
        raise ConsoleError("invalid feature level")
    obj: Json = {"version": 2, "features": features}
    for key, choices in OPTIONS.items():
        obj[key] = raw.get(key, choices[0])
        if obj[key] not in choices:
            raise ConsoleError(f"invalid {key}")
    for key, modes in CONDITIONS.items():
        mode = raw.get(key, "off")
        if mode not in modes:
            raise ConsoleError(f"invalid {key}")
        if mode != "off":
            if not features["scope_revision"] or obj["extraction"] in ("none", "oracle"):
                raise ConsoleError("条件子实验要求开启条件化局部更新并使用真实记忆")
            obj[key] = mode
    if obj.get("adaptive_schema") in (
        "rank",
        "aware",
        "recall",
        "revision",
        "semantic",
        "compiled",
        "verified",
        "domain",
        "layers",
    ) and (obj["reranker"] != "off" or features["evidence_sets"]):
        raise ConsoleError("字段排序需要关闭其他精排和多证据组合")
    if obj["fusion"] != "off" and obj["embedding"] == "off":
        raise ConsoleError("混合检索需要向量模型")
    if obj["lexical"].startswith("cjk23-") and obj["embedding"] != "off" and obj["fusion"] == "off":
        raise ConsoleError("检索实验需要词面召回，请启用混合检索或关闭向量模型")
    if obj["reranker"] in ("qwen3-8b-check", "qwen3-8b-direct") and (
        obj["extraction"] != "raw" or obj["rsi"] != "off" or features["evidence_sets"]
    ):
        raise ConsoleError("证据核验仅支持原文组，不能同时使用多证据组合或 RSI")
    if obj["reranker"] == "qwen3-8b-pre" and (features["evidence_sets"] or obj["rsi"] != "off"):
        raise ConsoleError("装包前精排暂不支持多证据组合或 RSI")
    if obj["extraction"] in ("none", "oracle") and (
        any(features.values())
        or obj["embedding"] != "off"
        or obj["reranker"] != "off"
        or obj["rsi"] != "off"
        or obj["lexical"] != "legacy"
    ):
        raise ConsoleError("无记忆与上界组不能同时启用检索功能")
    return obj


def project_profile(raw: Any) -> Json:
    """新建时合并文件默认值。完整策略直接验证，冻结的配置不重读文件。"""
    if not isinstance(raw, dict) or not isinstance(raw.get("features", {}), dict):
        raise ConsoleError("invalid retrieval options")
    if set(OPTIONS) <= raw.keys() and set(FEATURES) <= raw.get("features", {}).keys():
        return profile(raw)
    try:
        shared, overrides = load_switches()
    except ConfigError as exc:
        raise ConsoleError("无法读取配置，请检查 dmsa.toml 或 DMSA_CONFIG_FILE") from exc
    pairs = shared.pop("cjk_bigrams", None)
    if pairs is not None and type(pairs) is not bool:
        raise ConsoleError("features.cjk_bigrams 只能是 true 或 false")
    extra = overrides.pop("features", {})
    if not isinstance(extra, dict):
        raise ConsoleError("invalid [comparison.features]")
    defaults: Json = {}
    if pairs is not None:
        defaults["lexical"] = "cjk23" if pairs else "legacy"
    profile({"features": shared})
    defaults.update(overrides)
    defaults["features"] = {**shared, **extra}
    merged = profile(defaults)
    return profile({**merged, **raw, "features": {**merged["features"], **raw.get("features", {})}})


def needs_models(conn: Json) -> bool:
    """捕获所有可能发起模型调用的路径，含规则回退。"""
    policy = conn.get("retrieval")
    return bool(
        policy
        and (
            policy["embedding"] != "off"
            or any(policy.get(k, "off") != "off" for k in CONDITIONS)
            or policy["reranker"] != "off"
            or policy["extraction"] in ("cascade", "llm")
        )
    )


def diagnostic(snap: Json) -> bool:
    """上界只用于诊断，永不参加排名。"""
    return bool(snap.get("connection", {}).get("retrieval", {}).get("extraction") == "oracle")
