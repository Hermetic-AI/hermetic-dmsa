"""显式选择本机 Ollama，使用结构化输出提名领域字段。"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable

from dmsa.memory.coding.adaptive_values import KEYS
from dmsa.memory.coding.models import CodingMemoryError, require_identifier


def local_extractor(model: str) -> Callable[[str], str]:
    """仅向本机已安装的模型发送调用方选定的消息。"""
    require_identifier(model, "model")
    enums = {
        "role": ["observed", "declared"],
        "kind": ["enum", "number", "version", "date"],
        "op": ["eq", "ge", "le", "gt", "lt"],
        "state": ["bound", "unknown", "any", "na"],
    }
    props = {
        key: {"type": "string", **({"enum": enums[key]} if key in enums else {})}
        for key in sorted(KEYS)
    }
    schema = {
        "type": "array",
        "maxItems": 64,
        "items": {
            "type": "object",
            "properties": props,
            "required": sorted(KEYS),
            "additionalProperties": False,
        },
    }

    def generate(prompt: str) -> str:
        payload = json.dumps(
            {
                "model": model,
                "prompt": prompt,
                "stream": False,
                "think": False,
                "format": schema,
                "options": {"temperature": 0, "num_predict": 2048},
            }
        ).encode()
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate", payload, {"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                result = json.load(response)
            if result.get("done_reason") == "length" or not isinstance(result["response"], str):
                raise CodingMemoryError("incomplete local extraction")
            return str(result["response"])
        except (OSError, KeyError, ValueError, AttributeError, TypeError) as exc:
            raise CodingMemoryError("local extraction failed") from exc

    return generate
