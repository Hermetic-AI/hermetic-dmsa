"""在指定公开父版实例上分别观察一次成功替换和一次晚失败后的恢复。"""

import json
import sys
from itertools import islice, product
from pathlib import Path


class StopBatch(Exception):
    """在第一项被消费后中断迭代，标识预先安排的晚失败。"""


def snapshot(mapping, labels, ordered):
    """用稳定标签记录原对象，分别读取两个方向及适用的迭代顺序。"""
    result = {}
    for direction, view in (("forward", mapping), ("inverse", mapping.inverse)):
        try:
            pairs = [
                (labels[id(k)], labels[id(v)]) for k, v in islice(view.items(), len(labels) + 1)
            ]
            if len(pairs) > len(labels) or len(pairs) != len(view):
                raise ValueError("inconsistent iteration")
            result[direction] = sorted(pairs)
        except Exception as exc:
            result[direction] = type(exc).__name__
        if ordered:
            try:
                result[direction + "_order"] = [
                    labels[id(k)] for k in islice(view, len(labels) + 1)
                ]
            except Exception as exc:
                result[direction + "_order"] = type(exc).__name__
    if ordered:
        # 父版 _assoc_node 为每个条目维护一个顺序节点。迭代正常也可能残留多余的索引键。
        index = mapping._node_by_korv
        result["order_index_keys"] = sorted(
            labels.get(id(k), "unexpected") for k in islice(index, len(labels) + 1)
        )
    return result


def operands(fixtures, relation):
    """为键和值独立生成一对对象，避免始终把另一边当作普通新对象。"""
    if relation == "equal":
        return fixtures.Tagged(7, "old"), fixtures.Tagged(7, "new")
    if relation == "identical":
        item = object()
        return item, item
    if relation == "asymmetric":
        return fixtures.AsymStored(), fixtures.AsymLookup()
    if relation == "reversed":
        return fixtures.AsymLookup(), fixtures.AsymStored()
    return object(), object()


def observe(cls, fixtures, direction, keys, values, *, ordered, abort):
    """在三个初始条目之间替换中间条目，再比较外部可观察行为。"""
    oldkey, key = operands(fixtures, keys)
    oldvalue, value = operands(fixtures, values)
    first, last = (object(), object()), (object(), object())
    labels = {
        id(a): name
        for a, name in zip(
            (*first, *last, key, value, oldkey, oldvalue),
            (
                "first_key",
                "first_value",
                "last_key",
                "last_value",
                "key",
                "value",
                "oldkey",
                "oldvalue",
            ),
            strict=True,
        )
    }
    mapping = cls()
    view = mapping if direction == "forward" else mapping.inverse
    view.forceupdate([first, (oldkey, oldvalue), last])
    before = snapshot(mapping, labels, ordered)
    if not all(isinstance(v, list) for v in before.values()):
        raise ValueError("initial fixture unreadable")
    resumed = False
    during = None

    def batch():
        nonlocal resumed, during
        yield key, value
        resumed = True
        during = snapshot(mapping, labels, ordered)
        if abort:
            raise StopBatch()

    failure = "none"
    try:
        view.forceupdate(batch())
    except Exception as exc:
        failure = type(exc).__name__
    after = snapshot(mapping, labels, ordered)
    if abort:
        late = resumed and failure == "StopBatch"
        outcome = {"late_failure": late}
        outcome.update(
            {
                key: late and isinstance(after[key], list) and value == after[key]
                for key, value in before.items()
            }
        )
    else:
        fwd, inv = after["forward"], after["inverse"]
        outcome = {
            "commit": resumed and failure == "none",
            "bijection": isinstance(fwd, list)
            and isinstance(inv, list)
            and fwd == sorted((v, k) for k, v in inv),
        }
    return {
        "checks": outcome,
        "before": before,
        "after": after,
        "resumed": resumed,
        "during": during,
        "exception": failure,
    }


def main():
    """只导入当前检出中的包和固定的历史样本，输出逐场景 JSON。"""
    root = Path.cwd().resolve()
    sys.path[:0] = [str(root), str(root / "tests")]
    import bidict
    import bidict_test_fixtures as fixtures

    if not all(Path(mod.__file__).resolve().is_relative_to(root) for mod in (bidict, fixtures)):
        raise RuntimeError("probe imports outside checkout")
    results = {}
    relations = ("fresh", "identical", "equal", "asymmetric", "reversed")
    for kind, direction, keys, values in product(
        ("plain", "ordered"), ("forward", "inverse"), relations, relations
    ):
        cls = bidict.OrderedBidict if kind == "ordered" else bidict.bidict
        name = ".".join((kind, direction, keys, values))
        results[name] = {
            phase: observe(
                cls,
                fixtures,
                direction,
                keys,
                values,
                ordered=kind == "ordered",
                abort=phase == "rollback",
            )
            for phase in ("commit", "rollback")
        }
    sys.stdout.write(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    main()
