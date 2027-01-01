"""luna 的命令行入口。"""

from __future__ import annotations

import sys
from typing import Annotated

import typer

from luna import __version__
from luna.errors import LunaError
from luna.theme import console, error, warn


def _configure_help_theme() -> None:
    """让 Typer 的帮助信息也使用 Catppuccin 紫色系。"""
    import typer.rich_utils as ru

    ru.STYLE_OPTION = "bold #cba6f7"
    ru.STYLE_ARGUMENT = "bold #f5c2e7"
    ru.STYLE_COMMAND = "bold #cba6f7"
    ru.STYLE_SWITCH = "bold #94e2d5"
    ru.STYLE_NEGATIVE_OPTION = "bold #cba6f7"
    ru.STYLE_NEGATIVE_SWITCH = "bold #94e2d5"
    ru.STYLE_METAVAR = "bold #b4befe"
    ru.STYLE_USAGE = "bold #cba6f7"
    ru.STYLE_USAGE_COMMAND = "bold #b4befe"
    ru.STYLE_HELPTEXT_FIRST_LINE = "#cdd6f4"
    ru.STYLE_HELPTEXT = "#9399b2"
    ru.STYLE_REQUIRED_SHORT = "bold #f38ba8"
    ru.STYLE_REQUIRED_LONG = "#f38ba8"
    ru.STYLE_OPTION_HELP = "#9399b2"
    ru.STYLE_OPTION_DEFAULT = "#6c7086"
    ru.STYLE_OPTION_ENVVAR = "#6c7086"
    ru.STYLE_TYPES = "#94e2d5"
    ru.STYLE_TYPES_SEPARATOR = "#6c7086"
    ru.STYLE_OPTIONS_PANEL_BORDER = "#6c7086"
    ru.STYLE_COMMANDS_PANEL_BORDER = "#6c7086"
    ru.STYLE_ERRORS_PANEL_BORDER = "#f38ba8"
    ru.STYLE_ERRORS_SUGGESTION = "#f9e2af"
    ru.STYLE_ABORTED = "#f38ba8"
    ru.STYLE_DEPRECATED = "#6c7086"
    ru.STYLE_DEPRECATED_COMMAND = "#6c7086"
    ru.STYLE_COMMANDS_TABLE_FIRST_COLUMN = "bold #cba6f7"
    ru.STYLE_OPTIONS_TABLE_FIRST_COLUMN = "bold #cba6f7"


app = typer.Typer(
    name="luna",
    help=(
        "统一多个包管理器的命令行工具。\n\n"
        "用 [luna.pkg]管理器:包[/] 前缀指定某个管理器，或者用 [luna.pkg]luna use[/] 设置默认管理器。\n"
        "只输入 [luna.pkg]luna[/] 可查看欢迎页；[luna.pkg]luna cache purge[/] 清理所有可用包管理器的缓存。\n"
        "[luna.pkg]luna tui[/] 可打开交互式控制台；"
        "[luna.pkg]luna daemon start[/] 可启用后台缓存刷新；"
        "[luna.pkg]luna project[/] 管理当前 uv 项目；"
        "[luna.pkg]luna skills add owner/repo[/] 可安装并管理 skills（支持 --project）。"
    ),
    no_args_is_help=False,
    invoke_without_command=True,
    add_completion=True,
    rich_markup_mode="rich",
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _version_callback(value: bool) -> bool:
    if value:
        console.print(f"[luna.brand]luna[/] [luna.version]{__version__}[/]")
        raise typer.Exit()
    return value


@app.callback()
def _root_callback(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            help="显示版本并退出",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """统一多个包管理器的命令行工具。"""
    if ctx.invoked_subcommand is None:
        from luna.welcome import render_welcome

        render_welcome()
        raise typer.Exit()


@app.command("version")
def version_cmd() -> None:
    """显示 luna 版本。"""
    console.print(f"[luna.brand]luna[/] [luna.version]{__version__}[/]")


_COMMAND_MODULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("luna.commands.install", ("install", "i", "add", "uninstall", "remove", "rm")),
    ("luna.commands.search", ("search", "s", "find")),
    ("luna.commands.maintenance", ("update", "refresh", "upgrade", "up")),
    ("luna.commands.packages", ("list", "ls", "info", "show")),
    ("luna.commands.outdated", ("outdated", "old")),
    ("luna.commands.history", ("history", "hist")),
    ("luna.commands.use", ("use", "managers", "m")),
    ("luna.commands.doctor", ("doctor",)),
    ("luna.commands.tui", ("tui", "ui")),
)

_GROUP_MODULES: dict[str, str] = {
    "cache": "luna.commands.cache",
    "config": "luna.commands.config",
    "daemon": "luna.commands.daemon",
    "project": "luna.commands.project",
    "skills": "luna.commands.skills",
}


def _register_commands(target: str | None = None) -> None:
    """按需注册命令，只加载本次调用需要的命令模块，加快普通命令启动。"""
    from importlib import import_module

    if target in _GROUP_MODULES:
        module = import_module(_GROUP_MODULES[target])
        app.add_typer(getattr(module, f"{target}_app"), name=target)
        return

    selected: list[str] = []
    if target is not None:
        for module_name, names in _COMMAND_MODULES:
            if target in names:
                selected = [module_name]
                break

    if not selected:
        selected = [module_name for module_name, _ in _COMMAND_MODULES]
        for name, module_name in _GROUP_MODULES.items():
            module = import_module(module_name)
            app.add_typer(getattr(module, f"{name}_app"), name=name)

    for module_name in selected:
        module = import_module(module_name)
        module.register(app)


def _requested_command() -> str | None:
    """从命令行参数里取出要执行的子命令；根帮助 / 版本返回 None。"""
    for arg in sys.argv[1:]:
        if arg in {"-h", "--help", "--version", "-V"}:
            return None
        if arg.startswith("-"):
            continue
        return arg
    return None


def main() -> None:
    """控制台入口，统一处理 LunaError 和 Ctrl+C。"""
    args = sys.argv[1:]
    # Typer 的富文本帮助主题会额外导入 markdown 渲染，只在查看帮助时才加载
    if any(arg in {"-h", "--help"} for arg in args):
        _configure_help_theme()
    _register_commands(_requested_command())
    try:
        app()
    except LunaError as exc:
        error(str(exc))
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        console.print()
        warn("已取消。")
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
