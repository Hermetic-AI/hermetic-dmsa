"""缩短来源头时必须保留可追溯位置和完整代码行。"""

from types import SimpleNamespace

from benchmarks.coding.compact_history import compact_history


class Tokenizer:
    def encode(self, text):
        return SimpleNamespace(ids=list(text.encode("utf8")))


def test_two_sources_fit_and_keep_real_lines():
    raw = (
        "[request=aaaa session=x message=m]\n--- a/x.py\n+++ b/x.py\n"
        "@@ -1 +1 @@\n-old()\n+new()\n"
        "[request=bbbb session=y message=n]\n--- a/y.py\n+++ b/y.py\n"
        "@@ -3 +3 @@\n-old2()\n+new2()\n"
    )
    result = compact_history(raw, Tokenizer(), budget=200)
    assert "request=aaaa" in result
    assert "request=bbbb" in result
    assert "-old()\n+new()" in result
    assert "-old2()\n+new2()" in result
    assert len(Tokenizer().encode(result).ids) <= 200


def test_never_output_partial_line_or_ambiguous_header():
    raw = "[request=aaaa session=x]\n" + "a" * 300 + "\n[request=bbbb session=y]\n+small\n"
    text = compact_history(raw, Tokenizer(), budget=60)
    assert "a" * 30 not in text
    assert "+small" in text
    assert not compact_history("[request=bad\n+line", Tokenizer(), budget=200)


def test_never_cut_a_replacement_hunk_between_old_and_new_lines():
    raw = (
        "[request=aaaa session=x]\n--- a/x.py\n+++ b/x.py\n"
        "@@ -1 +1 @@\n-old()\n+new()\n"
        "@@ -2 +2 @@\n-short_old()\n+" + "x" * 180 + "\n"
    )
    text = compact_history(raw, Tokenizer(), budget=100)
    assert "-old()\n+new()" in text
    assert "-short_old()" not in text
    assert "@@ -2 +2 @@" not in text
