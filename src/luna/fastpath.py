"""高频命令的轻量快速路径，不加载 Typer / Rich。

这里集中放无参数欢迎页、版本、路径查询、缓存清理、守护进程以及
``skills path`` 等需要快速返回的命令，避免为简单查询付出完整 CLI 的启动成本。
"""

from __future__ import annotations

import sys
from collections.abc import Callable

from luna import __version__

HELP_FLAGS = {"-h", "--help"}


def _daemon_interval(args: list[str]) -> int:
    """解析后台守护进程的刷新间隔参数。"""
    interval = 1800
    index = 2
    while index < len(args):
        arg = args[index]
        if arg == "--interval" and index + 1 < len(args):
            try:
                interval = int(args[index + 1])
            except ValueError:
                pass
            index += 2
            continue
        if arg.startswith("--interval="):
            try:
                interval = int(arg.split("=", 1)[1])
            except ValueError:
                pass
        index += 1
    return interval


def _parse_interval_args(rest: list[str]) -> tuple[int, bool]:
    """严格解析 daemon start 的间隔参数，不认识的参数交给完整 CLI 处理。"""
    interval = 1800
    index = 0
    while index < len(rest):
        arg = rest[index]
        if arg in {"-i", "--interval"}:
            if index + 1 >= len(rest):
                return interval, False
            try:
                interval = int(rest[index + 1])
            except ValueError:
                return interval, False
            index += 2
            continue
        if arg.startswith("--interval="):
            try:
                interval = int(arg.split("=", 1)[1])
            except ValueError:
                return interval, False
            index += 1
            continue
        return interval, False
    return interval, True


def _handle_welcome(args: list[str]) -> bool:
    if args:
        return False
    from luna.welcome import render_welcome

    render_welcome()
    return True


def _handle_version(args: list[str]) -> bool:
    if args not in (["--version"], ["-V"], ["version"]):
        return False
    sys.stdout.write(f"luna {__version__}\n")
    return True


def _handle_config_path(args: list[str]) -> bool:
    if args != ["config", "path"]:
        return False
    from luna.paths import config_dir

    sys.stdout.write(str(config_dir() / "config.toml") + "\n")
    return True


def _handle_cache_path(args: list[str]) -> bool:
    if len(args) < 2 or args[:2] != ["cache", "path"]:
        return False
    rest = args[2:]
    if len(rest) > 1 or any(arg in HELP_FLAGS for arg in rest):
        return False
    from luna.cache import cache_section_path

    try:
        target = cache_section_path(rest[0] if rest else None)
    except ValueError:
        return False
    sys.stdout.write(str(target) + "\n")
    return True


def _handle_cache_clear(args: list[str]) -> bool:
    if args not in (["cache", "clear"], ["cache", "clean"], ["cache", "rm"]):
        return False
    from luna.cache import clear_cache, human_size
    from luna.term import note, ok

    count, freed = clear_cache()
    if count == 0:
        note("缓存已经是空的。")
    else:
        ok(f"已清除 {count} 个缓存文件，释放 {human_size(freed)}。")
    return True


def _handle_daemon_stop(args: list[str]) -> bool:
    if args != ["daemon", "stop"]:
        return False
    from luna.daemon import stop as stop_daemon
    from luna.errors import LunaError
    from luna.term import fail, note, ok

    try:
        stopped, pid = stop_daemon()
    except LunaError as exc:
        fail(str(exc))
        raise SystemExit(1) from None
    if stopped:
        ok(f"已停止守护进程（PID {pid}）。")
    else:
        note("守护进程当前没有运行。")
    return True


def _handle_daemon_start(args: list[str]) -> bool:
    if args[:2] != ["daemon", "start"] or any(arg in HELP_FLAGS for arg in args[2:]):
        return False
    interval, parsed = _parse_interval_args(args[2:])
    if not parsed:
        return False
    from luna.daemon import MIN_INTERVAL
    from luna.daemon import start as start_daemon
    from luna.errors import LunaError
    from luna.term import fail, note, ok

    try:
        if interval < MIN_INTERVAL:
            raise LunaError(f"刷新间隔不能小于 {MIN_INTERVAL} 秒。")
        started, pid = start_daemon(interval)
    except LunaError as exc:
        fail(str(exc))
        raise SystemExit(1) from None
    if started:
        ok(f"守护进程已启动（PID {pid}），每 {interval} 秒刷新一次缓存。")
        note("首次刷新在后台进行，可使用 luna daemon status 查看进度。")
    else:
        note(f"守护进程已经在运行（PID {pid}）。")
    return True


def _handle_config_get(args: list[str]) -> bool:
    if len(args) != 3 or args[:2] != ["config", "get"]:
        return False
    try:
        from luna.config import (
            CONFIG_KEYS,
            config_value,
            load_config,
            normalize_config_key,
        )

        key = normalize_config_key(args[2])
        if key not in CONFIG_KEYS:
            return False
        config = load_config()
        if key == "default" and not config.default:
            from luna.probe import default_manager_name

            value = config_value(
                config,
                key,
                detect_default=lambda: default_manager_name(config),
            )
        else:
            value = config_value(config, key)
        sys.stdout.write(value + "\n")
        return True
    except Exception:  # noqa: BLE001 - 任何错误都交给完整 CLI 显示主题化提示
        return False


def _handle_daemon_run(args: list[str]) -> bool:
    if len(args) < 2 or args[:2] != ["daemon", "run"]:
        return False
    if any(arg in HELP_FLAGS for arg in args[2:]):
        return False
    from luna.daemon import run_daemon

    raise SystemExit(run_daemon(_daemon_interval(args)))


def _handle_skills_path(args: list[str]) -> bool:
    if len(args) < 2 or args[:2] != ["skills", "path"]:
        return False
    project = False
    global_scope = False
    for arg in args[2:]:
        if arg in {"-p", "--project"}:
            project = True
        elif arg in {"-g", "--global"}:
            global_scope = True
        else:
            return False
    if project and global_scope:
        return False
    from luna.skills.locations import project_skills_root, skills_root

    target = project_skills_root() if project else skills_root()
    sys.stdout.write(str(target) + "\n")
    return True


def _handle_tui(args: list[str]) -> bool:
    """``luna tui`` / ``luna ui`` 直接进入 Textual，跳过 Typer / Rich 的加载。"""
    if not args or args[0] not in {"tui", "ui"}:
        return False
    rest = args[1:]
    manager: str | None = None
    index = 0
    while index < len(rest):
        arg = rest[index]
        if arg in {"-m", "--manager"}:
            if index + 1 >= len(rest):
                return False
            manager = rest[index + 1]
            index += 2
            continue
        if arg.startswith("--manager="):
            manager = arg.split("=", 1)[1]
            index += 1
            continue
        return False
    from luna.errors import LunaError
    from luna.term import fail

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        fail("luna tui 需要在交互式终端中运行。")
        raise SystemExit(1)
    from luna.tui import run_tui

    try:
        run_tui(manager=manager)
    except LunaError as exc:
        fail(str(exc))
        raise SystemExit(1) from None
    return True


FastPathHandler = Callable[[list[str]], bool]

# 按顺序尝试的快速路径表；返回 True 表示已经处理完成
FAST_PATHS: tuple[FastPathHandler, ...] = (
    _handle_welcome,
    _handle_version,
    _handle_config_path,
    _handle_config_get,
    _handle_cache_path,
    _handle_cache_clear,
    _handle_daemon_stop,
    _handle_daemon_start,
    _handle_daemon_run,
    _handle_skills_path,
    _handle_tui,
)


def dispatch_fast_path(args: list[str]) -> bool:
    """尝试用轻量路径处理命令；没有命中时返回 False 喵~"""
    for handler in FAST_PATHS:
        if handler(args):
            return True
    return False
