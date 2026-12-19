"""模型管理与调用测试。"""

from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, ConfigDict, Field

from dmsa import model_gateway as gateway
from dmsa.console.app_state import AppState
from dmsa.errors import ConsoleError


class Connection(BaseModel):
    """只接收部署方批准的连接别名。"""

    model_config = ConfigDict(extra="forbid")
    connection: str = Field(pattern="^[A-Z][A-Z0-9_]{0,39}$")
    protocol: Literal["openai", "responses", "ollama", "anthropic", "gemini"]


class Spec(Connection):
    """模型登记。"""

    model: str = Field(pattern="^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,150}$")
    kind: Literal["chat", "embedding"]
    tokens: int = Field(ge=1, le=100000)
    dimension: int = Field(ge=1, le=65536)
    timeout: int = Field(ge=1, le=180)


class Release(BaseModel):
    """发布请求。"""

    feature: str
    model: int
    base: int


def attach(app: FastAPI, state: AppState) -> None:
    """接入控制台既有权限。"""
    sec = state.security
    router = APIRouter(prefix="/api/gateway")
    edit = [Depends(sec.write)]
    run = [Depends(sec.model)]

    @router.get("", dependencies=[Depends(sec.read)])
    def read() -> dict[str, Any]:
        return gateway.snapshot()

    @router.post("/discover", dependencies=run)
    def discover(body: Connection) -> Any:
        return gateway.discover(body.model_dump())

    @router.post("/credential", dependencies=run + edit)
    def credential(body: dict[str, str]) -> bool:
        gateway.save_key(body.get("connection", ""), body.get("secret", ""))
        return True

    @router.post("/register", dependencies=edit)
    def register(body: Spec) -> bool:
        if ".." in body.model or (
            body.kind == "embedding" and body.protocol not in {"ollama", "openai"}
        ):
            raise ConsoleError("模型名称或协议不匹配")
        gateway.register(body.model_dump())
        return True

    @router.post("/test/{mid}", dependencies=run + edit)
    def test(mid: int, body: dict[str, Any]) -> Any:
        return gateway.probe(mid, body)

    @router.post("/publish", dependencies=run + edit)
    def publish(body: Release) -> bool:
        gateway.publish(body.feature, body.model, body.base)
        return True

    app.include_router(router)
