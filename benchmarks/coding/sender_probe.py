"""在指定检出中测量发送回调与一元辅助函数的返回关系，不输出对象地址。"""

import json
import sys
from functools import partial
from pathlib import Path


def _invoke(fn, sender, directory):
    """只记录真正接收当前 sender 的包内一元函数，以及可核实的返回关系。"""
    seen = {}

    def profile(frame, event, result):
        code = frame.f_code
        if event != "return" or code.co_argcount != 1 or code.co_kwonlyargcount:
            return
        if frame.f_locals.get(code.co_varnames[0]) is not sender:
            return
        path = Path(code.co_filename)
        if not path.is_absolute() or not path.is_relative_to(directory):
            return
        if type(result) is int and result == id(sender):
            relation = "address"
        elif type(result) is type(sender) and result == sender:
            relation = "value"
        else:
            return
        name = (path.relative_to(directory).as_posix(), code.co_name)
        seen.setdefault(name, set()).add(relation)

    previous = sys.getprofile()
    try:
        sys.setprofile(profile)
        fn()
    finally:
        sys.setprofile(previous)
    return seen


def _dispatch(source, first, second, directory):
    calls = []

    def receive(sender):
        calls.append(sender)

    connected = _invoke(
        partial(source.connect, receive, sender=first, weak=False), first, directory
    )
    sent = _invoke(partial(source.send, second), second, directory)
    return len(calls), connected, sent


def measure(signal, directory):
    """以全新的 Signal 分别执行同一对象、相等的不同对象和不同值的注册与发送。"""
    facts, common = {}, None
    keys = {}
    examples = {}
    factories = {
        "int": lambda i: int(str(987654321 + i)),
        "str": lambda i: bytearray(f"sender-{i}", "ascii").decode(),
        "object": lambda _: object(),
    }
    for kind, create in factories.items():
        cases = ("same", "unequal") if kind == "object" else ("same", "equal_distinct", "unequal")
        for variant in cases:
            first = create(0)
            second = first if variant == "same" else create(int(variant == "unequal"))
            if (first is second) != (variant == "same") or (first == second) != (
                variant != "unequal"
            ):
                raise ValueError("probe failed to construct the declared input relation")
            count, connected, sent = _dispatch(signal(), first, second, directory)
            label = kind + "." + variant
            if variant == "equal_distinct":
                examples[label] = first
            facts[label] = count
            pairs = {
                k: next(iter(v)) for k, v in connected.items() if len(v) == 1 and sent.get(k) == v
            }
            common = set(pairs) if common is None else common.intersection(pairs)
            keys[label] = pairs
    result = {"callbacks": facts, "examples": examples}
    if common and len(common) == 1:
        helper = next(iter(common))
        result["helper"] = "::".join(helper)
        result["keys"] = {label: row[helper] for label, row in keys.items()}
    return result


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    sys.path[:0] = [str(root / "src"), str(root)]
    import blinker

    directory = Path(blinker.__file__).resolve().parent
    if not directory.is_relative_to(root):
        raise RuntimeError("blinker was imported from outside the requested checkout")
    sys.stdout.write(json.dumps(measure(blinker.Signal, directory)))
