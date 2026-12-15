"""未见确认集生成器: 真值只取决于句子结构, 产出的题库能被 06 的加载器读入.

依次验证: 同一种子可复现、不同种子不同题; 静态自检通过 (每侧的必需依据在该侧来源里,
禁止出现的值来自题目里的某条来源); 中英文各半、八个题型轮转; 06 的加载器接受产出的文件;
旧确认集标注为已见; 自检能拦下被改坏的标准答案; 条数为零与单条等边界。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.memory_api.spec import load_cases, load_gold, match_gold
from tools.confirmation_set_families import FAMILIES, generate
from tools.confirmation_set_gen import SEEN_SINCE, audit, check, main, seen_cases, write

SEED = 20261215
# 题号里的题型短名 (与函数名不完全相同: field_change 记作 field)。
FAMILY_NAMES = (
    "paraphrase",
    "field",
    "order",
    "stopped",
    "rename",
    "isolation",
    "renewal",
    "synonym",
)


def families_of(cases: list[dict[str, object]]) -> list[str]:
    return [str(case["case_id"]).split("-")[2] for case in cases]


def test_the_same_seed_reproduces_the_same_cases() -> None:
    """正常路径: 同一种子两次生成逐字相同."""
    first_cases, first_gold = generate(SEED, 16)
    second_cases, second_gold = generate(SEED, 16)

    assert first_cases == second_cases
    assert first_gold == second_gold
    assert audit(first_cases, first_gold) == []


def test_another_seed_makes_other_cases() -> None:
    """边界: 换种子后题号与实体都变, 题型轮转不变."""
    cases, golds = generate(SEED + 1, 16)
    other, _ = generate(SEED, 16)

    assert cases != other
    assert families_of(cases) == families_of(other)
    assert audit(cases, golds) == []


def test_languages_and_families_rotate() -> None:
    """正常路径: 八个题型一轮英文、一轮中文; 每题两侧各有一个检索点, 改序题除外 (两个)."""
    cases, golds = generate(SEED, 32)
    languages = [str(case["case_id"]).split("-")[-3] for case in cases]

    assert languages[:16] == ["en"] * 8 + ["zh"] * 8
    assert len(FAMILIES) == len(FAMILY_NAMES)
    assert families_of(cases)[:8] == list(FAMILY_NAMES)
    assert families_of(cases)[16:] == families_of(cases)[:16]
    for case, gold in zip(cases, golds, strict=True):
        for side in ("left", "right"):
            probes = gold[side]["probes"]
            expected = 2 if case["case_id"].split("-")[2] == "order" else 1
            assert len(probes) == expected
            assert set(probes) == {str(search["probe_id"]) for search in case[side]["searches"]}


def test_written_files_load_through_the_benchmark_loader(tmp_path: Path) -> None:
    """正常路径: 写出的题库与标准答案能被 06 的加载器读入并一一对上."""
    cases = write(tmp_path / "set", SEED, 16)

    assert len(cases) == 16
    assert check(tmp_path / "set") == 16
    loaded, gold = load_cases(tmp_path / "set" / "cases.jsonl"), load_gold(
        tmp_path / "set" / "gold.jsonl"
    )
    match_gold(loaded, gold)
    assert [spec.case_id for spec in loaded] == [str(case["case_id"]) for case in cases]


def test_numeric_answers_carry_a_unit_or_date_suffix(tmp_path: Path) -> None:
    """边界: 标准答案里的数字都带着单位或日期后缀, 不与来源头里的哈希撞车."""
    _, golds = generate(SEED, 64)
    tokens = {
        token
        for gold in golds
        for side in ("left", "right")
        for probe in gold[side]["probes"].values()
        for token in probe["required"][0]
    }

    assert all(len(token) >= 6 for token in tokens if token.isdigit())
    assert any(token.endswith("日") for token in tokens)
    assert any(token.startswith("in ") for token in tokens)


def test_the_old_confirmation_set_is_marked_as_seen() -> None:
    """正常路径: 旧确认集的题号都出现在已见清单里, 带首次被看过的日期."""
    data = Path(__file__).resolve().parent.parent / "benchmarks/memory_api/data"
    path = data / "confirmation_cases.jsonl"
    if not path.exists():
        pytest.skip("仓库里没有旧确认集")
    old = [
        json.loads(line)["case_id"]
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    seen = seen_cases()

    assert [item["case_id"] for item in seen] == old
    assert len(old) == 8
    assert all(SEEN_SINCE in str(item["note"]) for item in seen)


def test_audit_catches_a_broken_answer() -> None:
    """异常路径: 必需依据不在来源里、禁止出现的值无处可来、两侧题号对不上, 都被拦下."""
    cases, golds = generate(SEED, 2)
    golds[0]["left"]["probes"]["p_day"]["required"] = [["周五"]]
    probe = golds[1]["right"]["probes"]["p_date"]
    probe["forbidden_current"] = ["99日"]
    golds[1]["case_id"] = "cf-holdout-other"

    problems = audit(cases, golds)

    # 改序题两侧共用同一个标准答案对象; 同义问法题左右两侧也共用一份。
    assert len(problems) == 4
    assert sum("必需依据不在来源里" in problem for problem in problems) == 2
    assert sum("forbidden_current 的值不在来源里" in problem for problem in problems) == 1
    assert sum("题号不一致" in problem for problem in problems) == 1


def test_write_refuses_to_emit_a_broken_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """异常路径: 自检不过时不写任何文件."""
    cases, golds = generate(SEED, 2)
    golds[0]["left"]["probes"]["p_day"]["required"] = [["周五"]]
    monkeypatch.setattr("tools.confirmation_set_gen.generate", lambda seed, count: (cases, golds))

    with pytest.raises(ValueError, match="生成器自检未通过"):
        write(tmp_path / "set", SEED, 2)
    assert list(tmp_path.iterdir()) == []


def test_count_edges() -> None:
    """边界: 零条、一条、恰好一轮与多一条."""
    assert generate(SEED, 0) == ([], [])
    assert [str(case["case_id"]).split("-")[-3] for case in generate(SEED, 1)[0]] == ["en"]
    nine = generate(SEED, 9)[0]
    assert [str(case["case_id"]).split("-")[-3] for case in nine] == ["en"] * 8 + ["zh"]


def test_cli_writes_three_files_and_checks_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """正常路径: 命令行入口写出三个文件, ``--check`` 用 06 的加载器核对."""
    out = tmp_path / "cli"

    main(["--seed", "5", "--count", "16", "--out", str(out), "--check"])

    assert sorted(path.name for path in out.iterdir()) == [
        "cases.jsonl",
        "gold.jsonl",
        "manifest.json",
    ]
    output = capsys.readouterr().out
    assert "自检通过" in output
    assert "核对通过: 16 题" in output
