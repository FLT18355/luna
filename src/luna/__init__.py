"""luna —— 统一多个包管理器的命令行工具。"""

from __future__ import annotations

import sys

__version__ = "0.1.3"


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


def main() -> None:
    """控制台脚本入口。

    无参数、版本和少数高频只读命令走轻量快速路径，避免加载 Typer / Rich；
    后台守护进程也直接进入，减少内存与启动开销。
    """
    args = sys.argv[1:]
    if not args:
        from luna.welcome import render_welcome

        render_welcome()
        return
    if args[0] in {"--version", "-V"} and len(args) == 1:
        sys.stdout.write(f"luna {__version__}\n")
        return
    if args == ["version"]:
        sys.stdout.write(f"luna {__version__}\n")
        return
    if args == ["config", "path"]:
        from luna.paths import config_dir

        sys.stdout.write(str(config_dir() / "config.toml") + "\n")
        return
    if len(args) == 3 and args[:2] == ["config", "get"]:
        try:
            from luna.config import CONFIG_KEYS, config_value, load_config
            from luna.errors import LunaError

            key = args[2]
            if key in CONFIG_KEYS:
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
                return
            raise LunaError("unknown key")
        except Exception:
            # 出错时交给完整 CLI，保证错误提示与主题样式一致
            pass
    if (
        len(args) >= 2
        and args[:2] == ["daemon", "run"]
        and not any(arg in {"-h", "--help"} for arg in args[2:])
    ):
        from luna.daemon import run_daemon

        raise SystemExit(run_daemon(_daemon_interval(args)))

    from luna.cli import main as cli_main

    cli_main()
