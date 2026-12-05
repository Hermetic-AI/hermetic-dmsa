"""在检出的 toolz 上观测序列边界；输入、参考函数和输出均可逐项检查。"""

import itertools
import json
import operator
import sys
from pathlib import Path


def measure(fn, name, values, form, option, *, prefix=False):
    """在小输入上核对完整结果，用限量读取单独观测首个输出。"""
    op = operator.add if option.startswith("add") else operator.mul
    # interpose 的父版说明要求只在相邻两项之间插入分隔符。
    expected = (
        [v for i, x in enumerate(values) for v in ((0, x) if i else (x,))]
        if name == "interpose"
        else list(itertools.accumulate(values, op, initial=2 if option.endswith("start") else None))
    )
    taken = []

    def stream():
        for v in values:
            taken.append(v)
            if prefix and len(taken) > 1:
                raise RuntimeError("read past first input")
            yield v

    seq = list(values) if form == "list" else stream()
    args = (
        (0, seq) if name == "interpose" else (op, seq, 2) if option.endswith("start") else (op, seq)
    )
    try:
        result = fn(*args)
        actual = list(itertools.islice(result, 1 if prefix else len(expected) + 1))
    except Exception as exc:
        actual = type(exc).__name__
    call_args = f"{'0' if name == 'interpose' else op.__name__}, {form}({values})"
    if option.endswith("start"):
        call_args += ", 2"
    return {
        "input": f"{name}({call_args}){', read first' if prefix else ', drain'}",
        "expected": expected[:1] if prefix else expected,
        "actual": actual,
    }


def main():
    """仅运行本地配方注册的两个函数，将逐案实际值送回调用方。"""
    root = Path.cwd().resolve()
    sys.path.insert(0, str(root))
    from toolz import itertoolz

    if not Path(itertoolz.__file__).resolve().is_relative_to(root):
        raise RuntimeError("package imported outside the candidate checkout")
    name = sys.argv[1]
    if name not in ("interpose", "accumulate"):
        raise ValueError("unregistered sequence operation")
    fn = getattr(itertoolz, name)
    rows = {}
    for option in ("0",) if name == "interpose" else ("add", "mul", "add_start", "mul_start"):
        for form in ("list", "iter"):
            for size, values in (("empty", []), ("one", [3]), ("several", [3, 2, 4])):
                label = f"{option}.{form}.{size}.drain.output"
                rows[label] = measure(fn, name, values, form, option)
            if form == "iter":
                rows[f"{option}.iter.several.first.output"] = measure(
                    fn, name, [3, 2, 4], form, option, prefix=True
                )
    sys.stdout.write(json.dumps(rows, sort_keys=True))


if __name__ == "__main__":
    main()
