"""在固定模型预算内保留多个来源的完整历史差异行。"""

import re

HEADER = re.compile(r"(?m)^\[request=([a-f0-9]{4,64}) [^\n]*\]\n")


def compact_history(raw, tokenizer, *, budget=256):
    """按原始顺序保留文件标识和整组差异，预算不足时丢弃整组。"""
    matches = list(HEADER.finditer(raw))
    if not matches:
        return ""
    segments = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        body = raw[match.end() : end]
        lines = body.splitlines()
        groups = []
        header = []
        hunk = []
        for line in lines:
            if line.startswith("--- "):
                if hunk:
                    groups.append((header, hunk))
                    hunk = []
                header = [line]
            elif line.startswith("+++ "):
                header.append(line)
            elif line.startswith("@@ "):
                if hunk:
                    groups.append((header, hunk))
                hunk = [line]
            elif line.startswith(("+", "-")) and not line.startswith(("++++", "----")):
                hunk.append(line)
        if hunk:
            groups.append((header, hunk))
        if groups:
            segments.append((match.group(1), groups))
    if not segments:
        return ""
    output = ""
    share = max(1, budget // min(2, len(segments)))
    for source, groups in segments:
        block = f"[request={source}]\n"
        included = False
        previous_header = None
        for header, hunk in groups:
            if not any(line.startswith(("+", "-")) for line in hunk):
                continue
            prefix = header if header != previous_header else []
            candidate = block + "".join(line + "\n" for line in [*prefix, *hunk])
            if len(tokenizer.encode(candidate).ids) > share:
                continue
            block = candidate
            included = True
            previous_header = header
        if included and len(tokenizer.encode(output + block).ids) <= budget:
            output += block
    return output
