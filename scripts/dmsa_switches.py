"""查看实际默认值，按需同步一个命名的横评项目，不修改其他项目。"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from pathlib import Path

import httpx

from dmsa.config import config_path, local_data
from dmsa.console.comparison.profiles import project_profile
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError, DMSAError
from dmsa.local_config import evaluation_defaults, http_defaults, memory_defaults, project_params
from dmsa.memory import load_policy

NAME = "DMSA 通用配置"
VERSION = "dmsa.toml"


def sync_project(client: httpx.Client, settings: Json) -> str:
    """只更新唯一匹配的专用项目，避免同名误写。"""
    response = client.get("/api/systems")
    response.raise_for_status()
    rows = [x for x in response.json()["items"] if x["name"] == NAME]
    connection = {"arm": "dmsa", "retrieval": settings}
    limits = project_params()
    if rows:
        previous = rows[0]
        if (
            len(rows) != 1
            or previous.get("version") != VERSION
            or previous["adapter_type"] != "local_python"
            or previous["connection"]["arm"] != "dmsa"
        ):
            raise ConsoleError("存在同名的其他项目，未覆盖")
        limits = {**previous["default_params"], **limits}
        if previous["connection"] == connection and previous["default_params"] == limits:
            return "配置已一致"
        result = client.patch(
            "/api/systems/" + previous["id"],
            json={"connection": connection, "default_params": limits},
        )
    else:
        result = client.post(
            "/api/systems",
            json={
                "name": NAME,
                "version": VERSION,
                "adapter_type": "local_python",
                "connection": connection,
                "default_params": limits,
            },
        )
    result.raise_for_status()
    if (
        result.json().get("connection") != connection
        or result.json().get("default_params") != limits
    ):
        raise ConsoleError("控制台未保存开关，请确认已运行新版服务")
    return "已同步"


def _launch() -> int:
    """显式启动独立横评控制台。端口和工作区与同步工具共用配置。"""
    from dmsa.console.cli import main as console_main

    settings = evaluation_defaults()
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", settings.port))
        except OSError as exc:
            raise ConsoleError(f"端口不可用，请检查 {settings.url}/#/systems") from exc
    os.environ["OPENAI_BASE_URL"] = settings.ollama + "/v1"
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ["NO_PROXY"] = "localhost,127.0.0.1"
    sys.stdout.write(f"{settings.url}/#/systems\n")
    return console_main(
        [
            "--host",
            "127.0.0.1",
            "--port",
            str(settings.port),
            "--repo-root",
            str(Path(settings.workspace).expanduser()),
            "--dataset-root",
            "benchmarks/comparison",
            "--allow-writes",
            "--allow-jobs",
            "--allow-models",
        ]
    )


def main() -> int:
    """默认只读。显式传入 --sync 才向本机控制台保存专用配置。"""
    args = argparse.ArgumentParser(description=__doc__)
    group = args.add_mutually_exclusive_group()
    group.add_argument("--console", action="store_true", help="启动本地评测控制台")
    group.add_argument("--sync", action="store_true", help="同步本机控制台的 DMSA 通用配置项目")
    options = args.parse_args()
    try:
        if options.console:
            return _launch()
        data = local_data()
        memory = memory_defaults(data)
        http = http_defaults(data)
        evaluation = evaluation_defaults(data)
        policy = load_policy()
        settings = project_profile({})
        runtime = {k: getattr(policy, k) for k in settings["features"]}
        runtime["cjk_bigrams"] = policy.cjk_bigrams
        sys.stdout.write(
            json.dumps(
                {
                    "file": str(config_path() or "内置默认值"),
                    "runtime": runtime,
                    "search": {
                        name: getattr(policy, name)
                        for name in ("chunk_size", "chunk_overlap", "candidate_limit", "max_tokens")
                    },
                    "feedback": memory.feedback,
                    "http_port": http.port,
                    "console": evaluation.url,
                    "comparison": settings,
                    "params": project_params(),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
        if options.sync:
            with httpx.Client(
                base_url=evaluation.url,
                trust_env=False,
                timeout=15,
            ) as client:
                if client.get("/api/systems").status_code == 401:
                    token = os.environ.get("DMSA_CONSOLE_TOKEN", "")
                    path = memory.path.resolve().parent / "console-token"
                    if not token and path.is_file():
                        token = path.read_text(encoding="utf-8").strip()
                    if token:
                        client.headers["Authorization"] = "Bearer " + token
                msg = sync_project(client, settings)
            sys.stdout.write(f"{NAME} · {msg} · {evaluation.url}/#/systems?switches=default\n")
    except DMSAError as exc:
        sys.stderr.write(exc.message + "\n")
        return 1
    except (httpx.HTTPError, OSError, ValueError):
        sys.stderr.write("未能同步。请检查本机控制台、令牌与写入权限。\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
