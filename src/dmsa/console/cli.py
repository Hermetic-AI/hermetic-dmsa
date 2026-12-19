"""``dmsa-console`` 命令行入口。

默认只读、只监听本机；写操作、后台任务与模型调用需要显式开关。
令牌优先从环境变量读取（避免出现在进程列表里）；环境变量为空且没有显式
``--no-auth`` 且未开启个人回环免登录时，生成令牌并保存到数据库同目录的 ``console-token``，
日志只提示令牌文件位置。
"""

from __future__ import annotations

import argparse
import os
import secrets
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

from dmsa.console.settings import DEFAULT_HOST, DEFAULT_PORT, ConsoleSettings
from dmsa.errors import ConsoleError
from dmsa.local_config import memory_defaults
from dmsa.observability import add_logging_args, apply_cli_logging, get_logger

_logger = get_logger("dmsa.console.cli")

#: 默认令牌文件名（与数据库同目录）。
TOKEN_FILE = "console-token"


def build_parser() -> argparse.ArgumentParser:
    """构造 CLI parser。"""
    parser = argparse.ArgumentParser(
        prog="dmsa-console",
        description="DMSA console — memory management, evaluation and dataset workbench",
    )
    parser.add_argument("--database", default=str(memory_defaults().path))
    parser.add_argument("--repo-root", default=".", help="repository root for benchmarks/datasets")
    parser.add_argument(
        "--dataset-root",
        action="append",
        default=[],
        help="extra directory allowed as evaluation dataset input (repeatable)",
    )
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--token-env",
        default="DMSA_CONSOLE_TOKEN",
        help="environment variable holding the bearer token (empty disables auth)",
    )
    parser.add_argument(
        "--no-auth",
        action="store_true",
        help="do not generate a default token when the token env var is empty",
    )
    parser.add_argument("--allow-writes", action="store_true", help="enable write endpoints")
    parser.add_argument("--allow-jobs", action="store_true", help="enable background job launching")
    parser.add_argument(
        "--allow-models", action="store_true", help="enable model-assisted policies and evaluation"
    )
    add_logging_args(parser)
    return parser


def token_path(database: Path) -> Path:
    """返回默认令牌的落盘路径：数据库所在目录下的 ``console-token``。"""
    return Path(database).parent / TOKEN_FILE


def ready_url(settings: ConsoleSettings, token: str) -> str:
    """返回带上令牌的启动 URL，前端启动时会读取并从地址栏抹掉 ``token``。"""
    return f"http://{settings.host}:{settings.port}/?token={token}"


def with_default_token(settings: ConsoleSettings) -> ConsoleSettings:
    """返回带默认访问令牌的设置：优先复用已落盘的令牌，缺失时才生成新的。

    复用已有令牌。生成的令牌无法保存时提示改用环境变量。
    """
    path = token_path(settings.database)
    try:
        token = path.read_text(encoding="utf-8").strip()
    except OSError:
        token = ""
    reused = bool(token)
    if not token:
        token = secrets.token_urlsafe(32)
    try:
        path.write_text(token, encoding="utf-8")
        os.chmod(path, 0o600)
    except OSError as exc:
        raise ConsoleError("cannot persist console token, set DMSA_CONSOLE_TOKEN") from exc
    _logger.warning(
        "console token ready in token file",
        url=f"http://{settings.host}:{settings.port}/",
        token_file=str(path),
        reused=reused,
    )
    return replace(settings, token=token)


def settings_from_args(args: argparse.Namespace) -> ConsoleSettings:
    """把解析后的参数转换成设置对象。"""
    settings = ConsoleSettings(
        database=args.database,
        host=args.host,
        port=args.port,
        token=os.environ.get(args.token_env, ""),
        allow_writes=args.allow_writes,
        allow_jobs=args.allow_jobs,
        allow_models=args.allow_models,
        repo_root=args.repo_root,
        dataset_roots=tuple(args.dataset_root),
    )
    local_opt_out = (
        settings.host in {"127.0.0.1", "::1"}
        and (Path.home() / ".dmsa" / "console-loopback-no-auth").is_file()
    )
    if not settings.token and not args.no_auth and not local_opt_out:
        return with_default_token(settings)
    return settings


def main(argv: Iterable[str] | None = None) -> int:
    """校验配置后启动 uvicorn。"""
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    apply_cli_logging(args)
    try:
        settings = settings_from_args(args)
    except ConsoleError as exc:
        raise SystemExit(exc.message) from exc
    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover - 依赖缺失路径
        raise SystemExit("install hermetic-dmsa[console] to run the console") from exc
    from dmsa.console.app import create_app

    _logger.info(
        "console listening",
        url=f"http://{settings.host}:{settings.port}",
        database=str(settings.database),
        repo_root=str(settings.repo_root),
        **settings.capabilities(),
    )
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,  # 查询串可能含旧版登录令牌，写请求仍由 AuditMiddleware 记录。
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
