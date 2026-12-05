"""HTTP 请求模型与安全规范化。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from dmsa.memory import CodingMemoryValidationError, ImagePart, SourceMessage, decode_image

Parts = list[dict[str, Any]]


def parse_parts(content: str | Parts) -> tuple[str, tuple[str | ImagePart, ...]]:
    """按协议顺序处理内联图片；明确拒绝远程地址和畸形部件。"""
    if isinstance(content, str):
        return content, ()
    pieces: list[str | ImagePart] = []
    size = 0
    for pos, part in enumerate(content):
        if (
            set(part) == {"type", "text"}
            and part["type"] == "text"
            and isinstance(part["text"], str)
        ):
            pieces.append(part["text"])
        elif set(part) == {"type", "image_url"} and part["type"] == "image_url":
            url = part["image_url"]
            if not isinstance(url, dict) or set(url) != {"url"} or not isinstance(url["url"], str):
                raise CodingMemoryValidationError("invalid image_url")
            image = decode_image(url["url"], pos)
            size += len(image.data)
            if size > 30 * 1024 * 1024:
                raise CodingMemoryValidationError("image request too large")
            pieces.append(image)
        else:
            raise CodingMemoryValidationError("invalid content part")
    text = "".join(p if isinstance(p, str) else f" [image {p.digest}] " for p in pieces)
    return text, tuple(pieces) if size else ()


class MessageContract(BaseModel):
    """来源消息保留部件顺序和可选时间戳。"""

    model_config = ConfigDict(extra="forbid")
    role: StrictStr
    content: StrictStr | Parts
    timestamp: StrictInt | None = Field(default=None, ge=0)

    def source(self) -> SourceMessage:
        """转换为公开 memory API 的消息对象。"""
        text, parts = parse_parts(self.content)
        return SourceMessage(self.role, text, self.timestamp, parts)


class AddContract(BaseModel):
    """原子写入请求。"""

    model_config = ConfigDict(extra="forbid")
    request_id: StrictStr
    messages: list[MessageContract] = Field(min_length=1)
    user_id: StrictStr
    session_id: StrictStr
    repo: StrictStr = ""


class SearchContract(BaseModel):
    """隔离在 user scope 内的检索请求。"""

    model_config = ConfigDict(extra="forbid")
    query: StrictStr | Parts
    valid_at: StrictStr | None = None
    known_at_revision: StrictInt | None = Field(default=None, ge=0)
    user_id: StrictStr
    top_k: StrictInt = Field(default=5, ge=1)
    task_id: StrictStr | None = None
    repo: StrictStr = ""
    options: list[StrictStr] = Field(default_factory=list)


def validate_message(contract: MessageContract) -> SourceMessage:
    """将领域校验错误统一为 HTTP contract 校验错误。"""
    try:
        return contract.source()
    except CodingMemoryValidationError as exc:
        raise CodingMemoryValidationError("invalid message") from exc
