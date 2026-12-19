"""横评数据集导入的持久性、预检、转换与错误边界。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dmsa.console.comparison import dataset_import
from tests.console_support import make_client
from tests.test_console_comparison import sample

CHECK = "/api/datasets/check"
IMPORT = "/api/datasets/import"


@pytest.fixture
def api(tmp_path: Path) -> TestClient:
    """测试仓库与真实用户的横评数据隔离。"""
    db = tmp_path / "db"
    db.touch()
    return make_client(db, tmp_path, allow_writes=True)


def payload(content: str) -> dict[str, Any]:
    """构造文件副本请求。"""
    return {"name": "示例", "filename": "问题.jsonl", "content": content}


def test_import_reopen_and_sample(api: TestClient, tmp_path: Path) -> None:
    data = payload("\ufeff" + "\n".join(json.dumps(sample(i)) for i in range(12)))
    result = api.post(CHECK, json=data).json()
    assert len(result["items"]) == 3
    assert result["total_cases"] == 12
    assert not api.get("/api/datasets").json()["registered"]
    saved = api.post(IMPORT, json=data).json()
    assert saved["splits"] == [{"count": 12, "name": "导入全量", "seed": None}]
    assert saved["storage"] == "import"
    assert not (tmp_path / "问题.jsonl").exists()
    client = make_client(tmp_path / "db", tmp_path, allow_writes=True)
    url = "/api/datasets/" + saved["id"]
    assert client.get(url).json()["total_cases"] == 12
    assert client.get(url + "/preview").json()["items"] == [sample(i) for i in range(10)]
    assert client.post(url + "/splits", json={"name": "new", "count": 2}).is_success
    assert client.post(url + "/splits", json={"name": "导入全量"}).status_code == 400


@pytest.mark.parametrize("reference", [False, True])
def test_all_samples(api: TestClient, tmp_path: Path, reference: bool) -> None:
    """全量搜索先于分页，列表不传对话，详情使用原始序号。"""
    rows = [sample(i) for i in range(503)]
    rows[500]["query"] = "Office"
    rows[501]["ground_truth"] = "Office 备用"
    rows[502]["sessions"][0][0]["content"] = "Office 会议"
    data = payload("\n".join(json.dumps(row) for row in rows))
    if reference:
        (tmp_path / "input.jsonl").write_text(data["content"], encoding="utf8")
        body = {"name": "记录", "source_path": "input.jsonl"}
        key = api.post("/api/datasets", json=body).json()["id"]
    else:
        key = api.post(IMPORT, json=data).json()["id"]
    url = f"/api/datasets/{key}/samples"
    reader = make_client(tmp_path / "db", tmp_path)
    page = reader.get(url).json()
    assert page["total"] == page["matched"] == 503
    assert len(page["items"]) == 500
    assert "sessions" not in page["items"][0]
    tail = reader.get(url, params={"offset": 500}).json()["items"]
    assert [r["case_id"] for r in tail] == ["500", "501", "502"]
    result = reader.get(url, params={"q": " office ", "offset": 2, "limit": 1}).json()
    assert result == {"matched": 3, "total": 503, "items": [tail[-1]]}
    assert tail[-1]["position"] == 502
    assert reader.get(url + "/502").json() == rows[-1]
    assert reader.get(url + "/503").status_code == 400
    assert reader.get(url, params={"q": "会议"}).json()["items"] == [tail[-1]]
    assert reader.get(url, params={"q": "%_"}).json()["matched"] == 0
    assert reader.get(url, params={"offset": 503}).json()["items"] == []
    for params in ({"offset": -1}, {"limit": 0}, {"limit": 501}):
        assert reader.get(url, params=params).status_code == 422
    if reference:
        (tmp_path / "input.jsonl").unlink()
        assert reader.get(url + "/0").status_code == 400
        assert reader.get(url).status_code == 400


@pytest.mark.parametrize("array", [True, False])
def test_json_mapping(api: TestClient, array: bool) -> None:
    row = {"qa": sample(1)}
    data = payload(json.dumps([row] if array else row))
    data.update(filename="test.json", field_mapping={k: "$.qa." + k for k in sample(1)})
    assert api.post(CHECK, json=data).json()["items"] == [sample(1)]
    assert api.post(IMPORT, json=data).json()["total_cases"] == 1


@pytest.mark.parametrize(
    "tail",
    ["{", json.dumps(sample(0)), "{}", "null", json.dumps({**sample(9), "ground_truth": []})],
)
def test_no_partial_import(api: TestClient, tail: str) -> None:
    data = payload("\n".join([*(json.dumps(sample(i)) for i in range(3)), tail]))
    for url in (CHECK, IMPORT):
        resp = api.post(url, json=data)
        assert resp.status_code == 400
        assert "第 4 行" in resp.json()["detail"]
    assert not api.get("/api/datasets").json()["registered"]


def test_legacy_split_and_keywords(api: TestClient) -> None:
    arc = {
        "arc_id": "one",
        "split": "dev",
        "scenario": "update",
        "turns": [{"user": "靠窗", "gold_writes": ["private"]}, {"user": "改成过道"}],
        "probes": [
            {"query": "选座", "expected_reply_contains": ["过道", "早班"]},
            {"query": "删除", "expected_reply_contains": []},
            {"query": "第二题", "expected_answer": "答案"},
        ],
    }
    data = payload(
        "\n".join(json.dumps(x) for x in [{**arc, "split": "test"}, {**arc, "probes": []}, arc])
    )
    data.update(format="fh", part="dev")
    result = api.post(CHECK, json=data).json()
    assert result["total_cases"] == 2
    assert result["no_probe"] == result["other_split"] == result["no_answer"] == 1
    assert result["keyword_cases"] == 1
    assert [r["ground_truth"] for r in result["items"]] == ["过道、早班", "答案"]
    assert "private" not in str(result)
    assert result["items"][0]["case_id"] == "one/1"
    assert api.post(IMPORT, json=data).json()["total_cases"] == 2
    data["part"] = "train"
    assert api.post(IMPORT, json=data).status_code == 400


def test_path_check_and_permissions(api: TestClient, tmp_path: Path) -> None:
    readonly = make_client(tmp_path / "db", tmp_path)
    data = payload(json.dumps(sample(1)))
    assert readonly.post(CHECK, json=data).is_success
    assert readonly.post(IMPORT, json=data).status_code == 403
    assert (
        api.post(IMPORT, json=data, headers={"Origin": "https://other.invalid"}).status_code == 403
    )
    (tmp_path / "test.json").write_text(data["content"], encoding="utf8")
    ref = {"source_path": "test.json"}
    assert api.post(CHECK, json=ref).json()["items"] == [sample(1)]
    assert api.post(IMPORT, json=ref).status_code == 400
    assert api.post(CHECK, json={"source_path": "../test.json"}).status_code == 400
    assert not api.get("/api/datasets").json()["registered"]


def test_reject_invalid_files(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    data = payload(json.dumps(sample(0)))
    for url in (CHECK, IMPORT):
        for filename in ("../x.jsonl", "x.csv", "C:\\temp.json"):
            assert api.post(url, json={**data, "filename": filename}).status_code == 400
        assert api.post(url, json=payload(" ")).status_code == 400
    monkeypatch.setattr(dataset_import, "MAX_FILE", 5)
    assert api.post(IMPORT, json=data).status_code == 400
    monkeypatch.setattr(dataset_import, "MAX_REQUEST", 8)
    assert api.post(CHECK, json=data).status_code == 400


def test_nested_general_questions(api: TestClient) -> None:
    row = {
        "id": "A",
        "messages": [{"role": "user", "content": "科幻"}],
        "questions": [
            {"id": 0, "question": "类型", "answer": "科幻"},
            {"id": 1, "question": "作者", "answer": "某人"},
        ],
        "partition": "reviews",
    }
    data = payload(json.dumps(row))
    data.update(format="nested", part="reviews", filename="reading.json")
    preview = api.post(CHECK, json=data).json()
    assert [i["case_id"] for i in preview["items"]] == ["A/0", "A/1"]
    assert api.post(IMPORT, json=data).json()["total_cases"] == 2
    data.update(part="other")
    assert api.post(IMPORT, json=data).status_code == 400
    data.update(part="all", content=json.dumps({**row, "questions": {}}))
    assert api.post(CHECK, json=data).status_code == 400
