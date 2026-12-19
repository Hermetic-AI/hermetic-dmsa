"""离线验证批次张量与指纹，不依赖本机权重。"""

from types import SimpleNamespace
from typing import Any

import pytest

from benchmarks.comparison import embedding_trial as trial
from benchmarks.comparison.embedding import INSTRUCT
from dmsa.errors import ConsoleError


def test_shapes(monkeypatch: pytest.MonkeyPatch) -> None:
    """乱序、不同长度，最后有效 token 不取填充位。"""
    np = pytest.importorskip("numpy")
    tok = SimpleNamespace(encode=lambda text: SimpleNamespace(ids=[int(c) for c in text]))

    def run(names: list[str], args: dict[str, Any]) -> list[Any]:
        assert args["attention_mask"].tolist() == [[1, 0, 0], [1, 1, 1]]
        assert args["position_ids"].tolist() == [[0, 0, 0], [0, 1, 2]]
        assert args["past"].shape == (2, 8, 0, 128)
        hidden = np.zeros((2, 3, 1024))
        hidden[0, 0, 2] = 1
        hidden[1, 2, 3] = 1
        return [hidden]

    specs = [
        SimpleNamespace(name=s, shape=["b", 8, "s", 128])
        for s in ("input_ids", "attention_mask", "position_ids", "past")
    ]
    monkeypatch.setattr(
        trial, "_onnx", lambda: (tok, SimpleNamespace(get_inputs=lambda: specs, run=run))
    )
    assert [v.index(1.0) for v in trial.batch_vectors(["123", "2"])] == [3, 2]
    with pytest.raises(ConsoleError):
        trial.batch_vectors([""])
    specs[0].shape[0] = 1
    with pytest.raises(ConsoleError):
        trial.batch_vectors(["2"])


def test_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    """任务指令使用独立缓存身份，默认走原指令。"""
    monkeypatch.setattr("benchmarks.comparison.embedding.digest", lambda *args: "test")
    model = trial.ExperimentalEmbedding(tasks=True)
    assert model.fingerprint != trial.ExperimentalEmbedding().fingerprint
    seen: list[str] = []

    def record(texts: list[str]) -> list[list[float]]:
        seen.extend(texts)
        return [[1.0]]

    monkeypatch.setattr(model, "_vectors", record)
    for query in ("现在喝什么", "过道", "订单编号"):
        model.embed_query(query)
    assert "preference" in seen[0]
    assert seen[1] == INSTRUCT + "过道"
    assert "identifier" in seen[2]
