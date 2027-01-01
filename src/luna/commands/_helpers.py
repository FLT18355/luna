"""子命令共用的小工具。"""

from __future__ import annotations

from collections.abc import Callable
from difflib import get_close_matches
from typing import Any, TypeVar

import typer

from luna.catalog import MANAGER_NAME_TO_MODULE
from luna.errors import LunaError
from luna.managers.base import PackageManager
from luna.models import InstallOptions
from luna.registry import resolve_default, resolve_manager, split_spec
from luna.theme import warn

F = TypeVar("F", bound=Callable[..., Any])

# 允许把未知参数透传给底层包管理器
EXTRA_ARGS_CONTEXT: dict[str, Any] = {
    "allow_extra_args": True,
    "ignore_unknown_options": True,
}


def add_command(
    app: typer.Typer,
    name: str,
    aliases: tuple[str, ...] = (),
    **kwargs: Any,
) -> Callable[[F], F]:
    """注册命令及其隐藏别名。"""

    def decorator(func: F) -> F:
        app.command(name, **kwargs)(func)
        for alias in aliases:
            app.command(alias, hidden=True, **kwargs)(func)
        return func

    return decorator


def split_passthrough(args: list[str]) -> tuple[list[str], list[str]]:
    """把剩余参数分成包名和透传选项（以 - 开头）。"""
    packages: list[str] = []
    extra: list[str] = []
    for arg in args:
        if arg.startswith("-") and arg != "-":
            extra.append(arg)
        else:
            packages.append(arg)
    return packages, extra


def complete_manager(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """给 -m/--manager 和 luna use 提供管理器名补全。"""
    from luna.registry import all_managers

    # ctx / args 由 Typer 传入，这里用不到
    del ctx, args
    results: list[tuple[str, str]] = []
    for cls in sorted(all_managers(), key=lambda item: item.name):
        if not cls.name.startswith(incomplete):
            continue
        status = "可用" if cls.available() else "未安装"
        results.append((cls.name, status))
    return results


def ready_manager(name: str) -> PackageManager:
    """解析并确认管理器可用，返回实例。"""
    cls = resolve_manager(name)
    if not cls.available():
        raise LunaError(
            f"未检测到 {cls.name}（找不到命令 {cls.executable}），请先安装它；"
            "可运行 luna managers 查看当前可用的管理器。"
        )
    return cls()


def resolve_package_groups(
    packages: list[str],
    manager_name: str | None,
) -> list[tuple[str, list[str]]]:
    """按前缀 / --manager / 默认管理器把包分组，保持出现顺序。"""
    if not packages:
        raise LunaError("请至少指定一个包，例如：luna i ripgrep。")

    forced: str | None = None
    if manager_name:
        forced = resolve_manager(manager_name).name

    default_name: str | None = None
    groups: dict[str, list[str]] = {}
    for spec in packages:
        prefix, package = split_spec(spec)
        if prefix is None and ":" in spec:
            guess = get_close_matches(spec.split(":", 1)[0], MANAGER_NAME_TO_MODULE, n=1)
            if guess:
                warn(
                    f"没有叫 {spec.split(':', 1)[0]} 的包管理器，"
                    f"你是想用 {guess[0]}:{spec.split(':', 1)[1]} 吗？"
                    f"现在把 {spec} 当成普通包名处理。"
                )
        if forced and prefix and prefix != forced:
            raise LunaError(f"包 {spec} 指定了 {prefix}，与 --manager {forced} 冲突。")
        if forced:
            name = forced
        elif prefix:
            name = prefix
        else:
            if default_name is None:
                default_name = resolve_default()
            name = default_name
        groups.setdefault(name, []).append(package)
    return list(groups.items())


def auto_confirm(yes: bool) -> bool:
    """合并 -y 选项与配置里的 auto_confirm；配置读取失败时只按 -y 判断。"""
    if yes:
        return True
    try:
        from luna.config import load_config

        return load_config().auto_confirm
    except LunaError:
        return False


def warn_ignored_install_flags(mgr: PackageManager, opts: InstallOptions, *, trust: bool = True) -> None:
    """提示用户某些安装选项会被当前管理器忽略。"""
    if opts.global_ and not mgr.supports_global:
        warn(f"{mgr.name} 不支持全局安装选项，已忽略 --global。")
    if opts.dev and not mgr.supports_dev:
        warn(f"{mgr.name} 不支持开发依赖选项，已忽略 --dev。")
    if trust and opts.trust and not mgr.supports_trust:
        warn(f"{mgr.name} 不支持 --trust，已忽略。")
