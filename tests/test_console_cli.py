"""控制台 CLI：默认访问令牌的生成、持久化与 ``--no-auth`` 开关。"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import pytest

from dmsa.console.cli import (
    TOKEN_FILE,
    build_parser,
    ready_url,
    settings_from_args,
    token_path,
)
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError
from tests.console_support import build_store


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """隔离本机用户的免登录设置。"""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))


def _args(database: Path, tmp_path: Path, *extra: str) -> argparse.Namespace:
    """解析指向临时数据库与仓库根的 CLI 参数。"""
    return build_parser().parse_args(
        ["--database", str(database), "--repo-root", str(tmp_path), *extra]
    )


def test_env_token_is_used_without_touching_the_token_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """环境变量里有令牌时直接使用，不生成也不落盘。"""
    database = build_store(tmp_path / "memory.sqlite")
    monkeypatch.setenv("DMSA_CONSOLE_TOKEN", "from-env")

    settings = settings_from_args(_args(database, tmp_path))

    assert settings.token == "from-env"
    assert not token_path(settings.database).exists()


def test_default_token_is_persisted_but_not_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """环境变量为空时生成随机令牌，日志只记录位置。"""
    database = build_store(tmp_path / "memory.sqlite")
    monkeypatch.delenv("DMSA_CONSOLE_TOKEN", raising=False)
    caplog.set_level(logging.WARNING, logger="dmsa.console.cli")

    with caplog.at_level(logging.WARNING, logger="dmsa.console.cli"):
        settings = settings_from_args(_args(database, tmp_path))

    path = token_path(settings.database)
    assert path.name == TOKEN_FILE
    assert path.parent == database.parent
    assert len(settings.token) >= 32
    assert path.read_text(encoding="utf-8") == settings.token
    record = caplog.records[-1]
    assert record.getMessage() == "console token ready in token file"
    assert record.url == "http://127.0.0.1:8765/"  # type: ignore[attr-defined]
    assert settings.token not in repr(vars(record))
    assert record.token_file == str(path)  # type: ignore[attr-defined]
    assert record.reused is False  # type: ignore[attr-defined]
    assert settings.capabilities()["token_required"] is True


def test_no_auth_keeps_token_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``--no-auth`` 保持既有行为：不生成令牌、不落盘。"""
    database = build_store(tmp_path / "memory.sqlite")
    monkeypatch.delenv("DMSA_CONSOLE_TOKEN", raising=False)

    settings = settings_from_args(_args(database, tmp_path, "--no-auth"))

    assert settings.token == ""
    assert not token_path(settings.database).exists()
    assert settings.capabilities()["token_required"] is False


def test_no_auth_does_not_override_an_env_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--no-auth`` 只影响缺令牌场景，显式提供的环境令牌仍然生效。"""
    database = build_store(tmp_path / "memory.sqlite")
    monkeypatch.setenv("DMSA_CONSOLE_TOKEN", "from-env")

    settings = settings_from_args(_args(database, tmp_path, "--no-auth"))

    assert settings.token == "from-env"


def test_custom_token_env_is_honoured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``--token-env`` 指向的变量有值时优先于默认令牌。"""
    database = build_store(tmp_path / "memory.sqlite")
    monkeypatch.delenv("DMSA_CONSOLE_TOKEN", raising=False)
    monkeypatch.setenv("ALT_CONSOLE_TOKEN", "alt-secret")

    settings = settings_from_args(_args(database, tmp_path, "--token-env", "ALT_CONSOLE_TOKEN"))

    assert settings.token == "alt-secret"


def test_generated_tokens_are_urlsafe_and_unique(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """令牌内容可安全放进 URL；删除令牌文件后会重新生成一个不同的令牌。"""
    database = build_store(tmp_path / "memory.sqlite")
    monkeypatch.delenv("DMSA_CONSOLE_TOKEN", raising=False)

    first = settings_from_args(_args(database, tmp_path)).token
    token_path(database).unlink()
    second = settings_from_args(_args(database, tmp_path)).token

    assert first != second
    assert set(first) <= set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    assert "=" not in first


def test_existing_token_file_is_reused_across_restarts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """重启控制台时复用已落盘的令牌，浏览器里保存的令牌继续有效。"""
    database = build_store(tmp_path / "memory.sqlite")
    monkeypatch.delenv("DMSA_CONSOLE_TOKEN", raising=False)
    caplog.set_level(logging.WARNING, logger="dmsa.console.cli")

    first = settings_from_args(_args(database, tmp_path))
    with caplog.at_level(logging.WARNING, logger="dmsa.console.cli"):
        second = settings_from_args(_args(database, tmp_path))

    assert second.token == first.token
    assert caplog.records[-1].reused is True  # type: ignore[attr-defined]


def test_settings_still_accept_empty_token(tmp_path: Path) -> None:
    """直接构造 ``ConsoleSettings(token="")`` 的调用方不受影响。"""
    database = build_store(tmp_path / "memory.sqlite")

    settings = ConsoleSettings(database=database, repo_root=tmp_path, token="")

    assert settings.token == ""
    assert settings.capabilities()["token_required"] is False


def test_missing_database_rejects_before_persisting_a_token(tmp_path: Path) -> None:
    """数据库不存在时先报错，不会留下一个孤立的令牌文件。"""
    args = _args(tmp_path / "missing.sqlite", tmp_path)

    with pytest.raises(ConsoleError, match="not found"):
        settings_from_args(args)

    assert not (tmp_path / TOKEN_FILE).exists()


def test_ready_url_matches_host_and_port(tmp_path: Path) -> None:
    """ready URL 由 host / port 与令牌拼成，前端据此读取 query 里的 token。"""
    database = build_store(tmp_path / "memory.sqlite")
    settings = ConsoleSettings(
        database=database, repo_root=tmp_path, host="127.0.0.1", port=9001, token="abc"
    )

    assert ready_url(settings, "abc") == "http://127.0.0.1:9001/?token=abc"


def test_parser_exposes_no_auth_flag() -> None:
    """parser 必须暴露 ``--no-auth``，且默认关闭。"""
    parser = build_parser()

    assert parser.parse_args([]).no_auth is False
    assert parser.parse_args(["--no-auth"]).no_auth is True
    assert parser.parse_args([]).token_env == "DMSA_CONSOLE_TOKEN"


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "0.0.0.0", "::", "192.168.1.2"])
def test_personal_loopback_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    """用户开关仅对回环地址生效，显式令牌仍优先。"""
    database = build_store(tmp_path / "memory.sqlite")
    marker = tmp_path / ".dmsa" / "console-loopback-no-auth"
    marker.parent.mkdir()
    marker.touch()
    args = _args(database, tmp_path, "--host", host, "--port", "8776")
    monkeypatch.delenv("DMSA_CONSOLE_TOKEN", raising=False)
    assert bool(settings_from_args(args).token) == (host not in {"127.0.0.1", "::1"})
    monkeypatch.setenv("DMSA_CONSOLE_TOKEN", "explicit")
    assert settings_from_args(args).token == "explicit"
