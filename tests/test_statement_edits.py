"""用真实原文核对跨文件编辑许可，并验证整份补丁的原子性。"""

import json

import pytest

from benchmarks.coding.edit_application import apply_edits
from benchmarks.coding.statement_edits import StatementEdits
from dmsa.memory import CodingMemoryValidationError

FILES = {"x.py": "def f(x):\n    return (\n        x+1)\n", "y.py": "def g(y):\n    return y - 1\n"}
SHOWN = {"x.py": "2|    return (\n3|        x+1)", "y.py": "2|    return y - 1"}


def test_trim_output_to_only_the_changed_statements(tmp_path):
    menu = StatementEdits(FILES, SHOWN)
    assert set(menu.choices) == {"x.py:2", "y.py:2"}
    text = json.dumps(
        {
            "edits": [
                {"at": "x.py:2", "replacement": "return x"},
                {"at": "y.py:2", "replacement": "return y"},
            ]
        }
    )
    for name, src in FILES.items():
        (tmp_path / name).write_text(src, "utf8")
    expanded = menu.expand(text)
    assert json.loads(expanded)["edits"][0]["last"] == 3
    assert apply_edits(tmp_path, SHOWN, expanded) == ("edited", "")
    assert (tmp_path / "y.py").read_text("utf8").endswith("    return y\n")
    assert menu.expand('{"edits":[]}') == '{"edits": []}'


@pytest.mark.parametrize(
    "edits",
    [
        [{"at": "x.py:3", "replacement": "return x"}],
        [{"at": "x.py:2", "replacement": "!"}],
        [{"at": "y.py:2", "replacement": "return y - 1"}],
        [{"at": "x.py:2", "replacement": "return 1"}, {"at": "x.py:2", "replacement": "return 2"}],
        [{"at": "unknown:2", "replacement": "return 1"}],
    ],
)
def test_reject_unknown_repeated_unchanged_or_invalid_before_applying(edits):
    with pytest.raises(CodingMemoryValidationError):
        StatementEdits(FILES, SHOWN).expand(json.dumps({"edits": edits}))


def test_a_partial_or_stale_statement_is_never_offered():
    menu = StatementEdits(FILES, {"x.py": "2|    return (", "y.py": "2|    return changed"})
    assert not menu.choices
    assert menu.schema["properties"]["edits"]["maxItems"] == 0
