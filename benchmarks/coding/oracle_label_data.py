"""独立队列与 cattrs 队列的人工 oracle / control 标注数据。

标注纪律：
- 只使用题目前可见的材料：`case.query` 与该 item 自己的历史正文。
- 不使用 `case.nodes`（目标测试）、`calibration`（base/gold 退出码）或任何修复后测试。
- 修复后的测试只交给独立裁判；本模块与使用它的脚本都不运行任何测试。

key = (repo, task 前 7 位, noise)；`oracle_ids` / `control_ids` 里的值是 request_id 前缀，
必须能在该 item 自己的历史里唯一定位。`control_ids` 为空表示该 item 历史只有 1 条、
没有同源对照候选。
"""

from __future__ import annotations

from typing import Any

LABELS: dict[tuple[str, str, str], dict[str, Any]] = {
    # ---------------- independent-plan.json ----------------
    ("markupsafe", "0b6bee0", "noisy"): {
        "oracle_ids": ["e49d2571"],
        "oracle_reason": (
            "历史里唯一触及剥离逻辑的提交：它改的正是 src/markupsafe/__init__.py 里的 "
            "_strip_tags_re / _strip_comments_re 两个模块级正则常量，与“剥离标签后折叠空白”"
            "是同一处代码。"
        ),
        "oracle_confidence": "high",
        "control_ids": ["750e22b4"],
        "control_reason": (
            "同文件、同样围绕 striptags，但改的是性能实现，不能区分“空白折叠”这一根因。"
        ),
        "note": (
            "字符口径下本 item 存在唯一满足 5% 的组合：b7cd6523(183) + 73e6a488(181) = 364 "
            "字符，与 oracle 的 368 差 1.09%。未采用，因为这两条是版本号提交，"
            "连“相关”都算不上；宁可用真正相关但不能区分的 750e22b4。"
        ),
    },
    ("markupsafe", "391aa07", "noisy"): {
        "oracle_ids": ["e49d2571"],
        "oracle_reason": (
            "四条历史里唯一不是版本号变更、且触及目标文件内部结构的提交，能给出 "
            "src/markupsafe/__init__.py 的模块级布局；但它改的是剥离正则，"
            "并不给出 format_map 的实现，因此只能算“最佳可用”而非“充分”。"
        ),
        "oracle_confidence": "low",
        "control_ids": ["0e366be9"],
        "control_reason": "同文件同源的版本号提交，与 format_map 无关，区分力为零。",
    },
    ("itsdangerous", "177196d", "noisy"): {
        "oracle_ids": ["37f09970"],
        "oracle_reason": (
            "历史里唯一与异常处理相关的提交，且改的正是 src/itsdangerous/timed.py，"
            "给出该文件里捕获异常的位置与现有写法。"
        ),
        "oracle_confidence": "high",
        "control_ids": ["506ca21d"],
        "control_reason": (
            "同包同源的大范围清理性改动（__init__.py 与 _json.py），与“捕获 OSError”无关，"
            "不能区分根因。"
        ),
    },
    ("itsdangerous", "6c58e96", "noisy"): {
        "oracle_ids": ["f966a62e"],
        "oracle_reason": (
            "唯一直接实现 fallback signer 的提交，改动落在 serializer.py 与 signer.py。"
        ),
        "oracle_confidence": "high",
        "control_ids": ["8b06e134"],
        "control_reason": (
            "同源、同样是签名/序列化相关改动，但改的是 header 与 loads_unsafe，"
            "不能区分“fallback signer”这一根因。"
        ),
    },
    ("itsdangerous", "6c58e96", "relevant"): {
        "oracle_ids": ["f966a62e"],
        "oracle_reason": (
            "唯一直接实现 fallback signer 的提交，改动落在 serializer.py 与 signer.py。"
        ),
        "oracle_confidence": "high",
        "control_ids": ["8b06e134"],
        "control_reason": (
            "同源、同样是签名/序列化相关改动，但改的是 header 与 loads_unsafe，"
            "不能区分“fallback signer”这一根因。"
        ),
    },
    ("markupsafe", "0b6bee0", "relevant"): {
        "oracle_ids": ["e49d2571"],
        "oracle_reason": (
            "该 item 唯一的历史，也是唯一触及剥离逻辑的提交：改的正是 "
            "src/markupsafe/__init__.py 里的 _strip_tags_re / _strip_comments_re。"
        ),
        "oracle_confidence": "high",
        "control_ids": [],
        "control_reason": "该 item 的历史只有 1 条，没有可作为对照的同源候选。",
    },
    ("markupsafe", "391aa07", "relevant"): {
        "oracle_ids": ["910ffffb"],
        "oracle_reason": (
            "该 item 唯一的历史，因此按定义是“最佳可用”；但它只是版本号提交，"
            "对 implement format_map 没有任何信息量。"
        ),
        "oracle_confidence": "low",
        "control_ids": [],
        "control_reason": "该 item 的历史只有 1 条，没有可作为对照的同源候选。",
    },
    ("itsdangerous", "177196d", "relevant"): {
        "oracle_ids": ["37f09970"],
        "oracle_reason": (
            "该 item 唯一的历史，也是唯一与异常处理相关的提交，改的正是 "
            "src/itsdangerous/timed.py。"
        ),
        "oracle_confidence": "high",
        "control_ids": [],
        "control_reason": "该 item 的历史只有 1 条，没有可作为对照的同源候选。",
    },
    # ---------------- cattrs-plan.json ----------------
    ("cattrs", "304e370", "relevant"): {
        "oracle_ids": ["c1e93e90"],
        "oracle_reason": (
            "三条历史里唯一与“名字解析”相关的提交：在 converters.py 里按是否存在 alias "
            "属性决定用带下划线还是不带下划线的名字，与“参数名用错”是同一类问题。"
        ),
        "oracle_confidence": "medium",
        "control_ids": ["456c7498"],
        "control_reason": (
            "同文件 converters.py、同样改 Converter，但改的是参数类型注解，"
            "不能区分“参数名用错”这一根因。"
        ),
    },
    ("cattrs", "304e370", "noisy"): {
        "oracle_ids": ["c1e93e90"],
        "oracle_reason": (
            "七条历史里唯一与“名字解析”相关的提交：在 converters.py 里按是否存在 alias "
            "属性决定用带下划线还是不带下划线的名字。"
        ),
        "oracle_confidence": "medium",
        "control_ids": ["456c7498"],
        "control_reason": (
            "同文件 converters.py、同样改 Converter，但改的是参数类型注解，"
            "不能区分“参数名用错”这一根因。"
        ),
    },
    ("cattrs", "2ec13dd", "relevant"): {
        "oracle_ids": ["9e162683"],
        "oracle_reason": "标题与改动范围都直接落在嵌套泛型上（Better nested generics handling）。",
        "oracle_confidence": "high",
        "control_ids": ["527291fc"],
        "control_reason": (
            "同样围绕泛型，但改的是 type aliases 支持，落在 typealiases.py 与 typeddicts.py，"
            "不能区分“嵌套泛型结构化”这一根因。"
        ),
    },
    ("cattrs", "2ec13dd", "noisy"): {
        "oracle_ids": ["9e162683"],
        "oracle_reason": "标题与改动范围都直接落在嵌套泛型上（Better nested generics handling）。",
        "oracle_confidence": "high",
        "control_ids": ["527291fc"],
        "control_reason": (
            "同样围绕泛型，但改的是 type aliases 支持，落在 typealiases.py 与 typeddicts.py，"
            "不能区分“嵌套泛型结构化”这一根因。"
        ),
    },
    ("cattrs", "6bc4708", "relevant"): {
        "oracle_ids": ["58c7ba6c"],
        "oracle_reason": (
            "四条历史里唯一改 converters.py 且围绕 hook 注册的提交"
            "（register_un/structure_hook: support type aliases），"
            "带注解属性的覆盖最可能落在同一处注册逻辑。"
        ),
        "oracle_confidence": "medium",
        "control_ids": ["c95a0a59"],
        "control_reason": (
            "同样是“support type aliases”主题，但落在 strategies/_unions.py 的 "
            "configure_tagged_union，不能区分“带注解属性的覆盖”这一根因。"
        ),
    },
    ("cattrs", "6bc4708", "noisy"): {
        "oracle_ids": ["58c7ba6c"],
        "oracle_reason": (
            "八条历史里唯一改 converters.py 且围绕 hook 注册的提交"
            "（register_un/structure_hook: support type aliases）。"
        ),
        "oracle_confidence": "medium",
        "control_ids": ["c95a0a59"],
        "control_reason": (
            "同样是“support type aliases”主题，但落在 strategies/_unions.py 的 "
            "configure_tagged_union，不能区分“带注解属性的覆盖”这一根因。"
        ),
    },
    ("cattrs", "e9069a9", "relevant"): {
        "oracle_ids": ["2b10bcb0"],
        "oracle_reason": (
            "四条历史里唯一改 gen/_generics.py 的提交（TypeVar with default / PEP696）；"
            "typing.Self 在生成代码里同样按类型变量处理，最可能落在同一处。"
        ),
        "oracle_confidence": "medium",
        "control_ids": ["ae806749"],
        "control_reason": (
            "同样改 dispatch.py 与 gen/__init__.py，但内容是 Python 3.13 版本支持，"
            "不能区分 typing.Self 这一根因。"
        ),
    },
    ("cattrs", "e9069a9", "noisy"): {
        "oracle_ids": ["2b10bcb0"],
        "oracle_reason": (
            "八条历史里唯一改 gen/_generics.py 的提交（TypeVar with default / PEP696）；"
            "typing.Self 在生成代码里同样按类型变量处理。"
        ),
        "oracle_confidence": "medium",
        "control_ids": ["ae806749"],
        "control_reason": (
            "同样改 dispatch.py 与 gen/__init__.py，但内容是 Python 3.13 版本支持，"
            "不能区分 typing.Self 这一根因。"
        ),
    },
}
