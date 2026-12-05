"""只把补读额度交给父版本里尚未展示且有历史出处的位置。"""

import re

from benchmarks.coding.public_cases import parent_test
from benchmarks.coding.public_replay import BUDGET
from benchmarks.coding.public_solver import excerpts, package_files
from dmsa.memory import SourceReader


def targeted(root, repo, query, evidence, mode, tok):
    """独立记录每一个有出处目标的去向，最多返回两个不重叠的窗口。"""
    files = package_files(root, repo)
    shown = {
        p: set(map(int, re.findall(r"^(\d+)\|", s, re.M)))
        for p, s in excerpts(root, query, repo).items()
    }
    prefix = evidence.partition("[request=")[0] if evidence.startswith("[history-chain]") else ""
    points = dict(re.findall(r"^(entry|implementation)=([^\s]+) @[a-f0-9]{64}$", prefix, re.M))
    check = re.search(
        r"^(?:patch_check|historical_test)=([^\s]+)::([^\s]+) PASSED @([a-f0-9]{64})$", prefix, re.M
    )
    if mode == 2 and check:
        # 匹配最外层路径以及 pytest 类/方法。参数化实例使用同一测试定义。
        node = (check[1] + "::" + check[2]).split("::")
        file, symbol = node[0], ".".join(node[1:]).partition("[")[0]
        if check[0].startswith("historical_test="):
            origin = re.search(
                r"^historical_test_definition=(\S+?)::([\w.]+) @([a-f0-9]{64})$", prefix, re.M
            )
            if (
                origin
                and origin[3] == check[3]
                and origin[2].split(".")[-1] == symbol.split(".")[-1]
            ):
                file, symbol = origin[1], origin[2]
        code = parent_test(root, file)
        if code is not None:
            files[file] = code
        points["test"] = file + "::" + symbol
    reader = SourceReader(files)
    roles = ("implementation", "test", "entry") if mode == 2 else ("entry",) if mode else ()
    targets = []
    audit = {}
    for role in roles:
        label = points.get(role, "")
        path, sep, symbol = label.partition("::")
        if not sep:
            audit[role] = "no_evidence"
            continue
        state = reader.target_status((path, symbol), shown)
        audit[role] = state
        if state == "unseen" and (path, symbol) not in [t for _, t in targets]:
            targets.append((role, (path, symbol)))

    def size(text):
        return len(tok.encode(text).ids)

    reads = []
    for i, (role, target) in enumerate(targets):
        used = size(reads[0].text + "\n") if reads else 0
        budget = (BUDGET - 4) // 2 if not reads and i + 1 < len(targets) else BUDGET - used
        item = reader.read(
            query,
            "",
            shown,
            target=target,
            token_count=size,
            max_tokens=max(1, budget),
            prefer_complete=role == "test",
        )
        if item is None or size("\n".join(v.text for v in [*reads, item])) > BUDGET:
            audit[role] = "outside_budget"
            continue
        audit[role] = "delivered"
        reads.append(item)
        shown.setdefault(item.path, set()).update(range(item.first, item.first + len(item.lines)))
        if len(reads) == 2:
            break
    # 有具体目标却已读全时，保留空窗口。没有任何出处时只按题面读一次。
    if not reads and not any(k in points for k in roles):
        item = reader.read(query, "", shown, token_count=size, max_tokens=BUDGET)
        if item:
            audit["fallback"] = "query"
            reads.append(item)
    return [*reads, None, None][:2], audit
