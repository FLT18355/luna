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


def _localize_typer() -> None:
    """把 Typer 内置的英文提示换成中文（用法、面板标题、--help 说明等）。"""
    import typer.rich_utils as ru
    from typer._click import formatting
    from typer._click.core import Command

    ru.OPTIONS_PANEL_TITLE = "选项"
    ru.COMMANDS_PANEL_TITLE = "命令"
    ru.ARGUMENTS_PANEL_TITLE = "参数"
    ru.ERRORS_PANEL_TITLE = "错误"
    ru.ABORTED_TEXT = "已取消。"
    ru.RICH_HELP = "运行 [blue]'{command_path} {help_option}'[/] 查看帮助。"
    ru.REQUIRED_SHORT_STRING = "*"
    ru.REQUIRED_LONG_STRING = "[必填]"

    original_help_option = Command.get_help_option

    def get_help_option(self, ctx):  # noqa: ANN001, ANN202 - 包装 Typer 内部实现
        option = original_help_option(self, ctx)
        if option is not None:
            option.help = "显示帮助并退出"
        return option

    Command.get_help_option = get_help_option

    # 帮助里不再显示 <str> / <bool> 这类类型噪音
    from typer.core import TyperArgument, TyperOption

    TyperOption.display_type_rich = lambda self, ctx: None  # noqa: ARG005
    TyperArgument.display_type_rich = lambda self, ctx: None  # noqa: ARG005

    # 补全相关的两个内置选项也换成中文
    from typer import models
    from typer import completion as typer_completion

    for factory in (
        typer_completion._install_completion_placeholder_function,
        typer_completion._install_completion_no_auto_placeholder_function,
    ):
        for info in getattr(factory, "__defaults__", None) or ():
            if not isinstance(info, models.OptionInfo):
                continue
            decls = " ".join(str(part) for part in (info.param_decls or ()))
            if "--install-completion" in decls:
                info.help = "为当前 shell 安装补全"
            elif "--show-completion" in decls:
                info.help = "显示补全脚本，方便手动安装"

    # 常见的参数错误提示换成中文
    from typer._click.exceptions import ClickException, NoSuchOption

    replacements = (
        ("No such option: ", "没有这个选项："),
        ("No such command ", "没有这个命令 "),
        ("Did you mean ", "你是想用 "),
        ("Possible options: ", "可选："),
        ("Missing option ", "缺少选项 "),
        ("Missing argument ", "缺少参数 "),
        ("Missing parameter: ", "缺少参数："),
        ("Got unexpected extra argument", "多余的参数"),
        ("Got unexpected extra option", "多余的选项"),
        ("Invalid value for ", "无效的值 "),
    )

    import re

    command_typo = re.compile(r"^No such command (?P<name>.*?)\. Did you mean (?P<sug>.*)\?$")

    def translate(message: str) -> str:
        typo = command_typo.match(message)
        if typo is not None:
            return f"没有这个命令 {typo['name']}，你是想用 {typo['sug']} 吗？"
        for english, chinese in replacements:
            message = message.replace(english, chinese)
        return message

    for exception in (ClickException, NoSuchOption):
        original_format = exception.format_message

        def format_message(self, _original=original_format):  # noqa: ANN001, ANN202
            return translate(_original(self))

        exception.format_message = format_message

    original_usage = formatting.HelpFormatter.write_usage

    def write_usage(self, prog, args="", prefix=None):  # noqa: ANN001, ANN202
        return original_usage(self, prog, args, prefix or "用法: ")

    formatting.HelpFormatter.write_usage = write_usage


_localize_typer()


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
    ("luna.commands.packages", ("list", "ls", "info", "show", "which", "where", "stats", "stat")),
    ("luna.commands.snapshot", ("snapshot", "snap", "restore", "apply")),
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
    "mise": "luna.commands.mise",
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
