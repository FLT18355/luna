"""use / managers 命令。"""

from __future__ import annotations

import shutil
from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.commands._helpers import add_command, complete_manager
from luna.config import Config, load_config, save_config
from luna.errors import LunaError
from luna.managers.base import ACTION_LABELS, PackageManager
from luna.probe import available_map, cached_version, cached_versions
from luna.registry import all_managers, resolve_default, resolve_manager
from luna.theme import console, info, success

STATUS_STYLES: dict[str, str] = {
    "默认": "bold #cba6f7",
    "已纳入": "#b4befe",
    "可用": "#a6e3a1",
    "未安装": "#6c7086",
}

CATEGORY_LABELS: dict[str, str] = {
    "system": "系统",
    "aur": "AUR",
    "universal": "通用应用",
    "js": "JavaScript",
    "python": "Python",
    "rust": "Rust",
    "version": "版本管理",
}


def _status_text(
    cls,
    config: Config,
    actual_default: str | None,
    *,
    available: bool | None = None,
) -> Text:
    badges: list[str] = []
    if cls.name == actual_default:
        badges.append("默认")
    if cls.name in config.enabled:
        badges.append("已纳入")
    is_available = cls.available() if available is None else available
    if not is_available:
        badges.append("未安装")
    elif not badges:
        badges.append("可用")

    text = Text()
    for index, badge in enumerate(badges):
        if index:
            text.append(" · ", style="luna.muted")
        text.append(badge, style=STATUS_STYLES.get(badge, "luna.desc"))
    return text


def render_managers_table(*, refresh: bool = False) -> None:
    """展示所有内置管理器的可用性、启用状态和版本。"""
    config = load_config()
    try:
        actual_default: str | None = resolve_default()
    except LunaError:
        actual_default = None

    table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="luna.manager",
        padding=(0, 1),
        expand=False,
    )
    table.add_column("NAME", no_wrap=True)
    table.add_column("STATUS", no_wrap=True)
    table.add_column("VERSION", no_wrap=True, overflow="ellipsis", max_width=30)
    table.add_column("DESCRIPTION", no_wrap=True, overflow="ellipsis", max_width=30)

    managers = all_managers()
    available_paths = available_map(refresh=refresh)
    available_managers = [cls for cls in managers if available_paths.get(cls.name)]
    # 批量读取缓存的版本，只对缺失或 --refresh 的管理器并行探测
    versions = cached_versions(available_managers, refresh=refresh)

    for cls in managers:
        available = bool(available_paths.get(cls.name))
        version = versions.get(cls.name) if available else ""
        version = version or ""
        if len(version) > 34:
            version = version[:31] + "..."
        table.add_row(
            Text(cls.name, style="luna.pkg"),
            _status_text(cls, config, actual_default, available=available),
            Text(version or "-", style="luna.version"),
            Text(cls.summary, style="luna.desc"),
        )

    available_count = len(available_managers)
    console.print(
        f"[luna.brand]支持的包管理器[/] [luna.desc]共 {len(managers)} 个，当前可用 {available_count} 个[/]"
    )
    console.print(table)
    info(
        "使用 [luna.pkg]luna use <管理器>[/] 纳入并设为默认；"
        "[luna.pkg]luna managers <管理器>[/] 查看详情；"
        "[luna.pkg]luna managers --refresh[/] 重新探测版本。"
    )


def render_manager_detail(name: str, *, refresh: bool = False) -> None:
    """展示单个管理器的详细信息。"""
    cls: type[PackageManager] = resolve_manager(name)
    config = load_config()
    try:
        actual_default: str | None = resolve_default()
    except LunaError:
        actual_default = None

    available = cls.available()
    path = shutil.which(cls.executable) or ""
    version = cached_version(cls, refresh=refresh) if available else None
    categories = " / ".join(CATEGORY_LABELS.get(item, item) for item in cls.categories) or "-"
    capabilities = "、".join(
        label for action, label in ACTION_LABELS.items() if cls.supports(action)
    )

    features: list[str] = []
    if cls.requires_root:
        features.append("需要 root")
    if cls.supports_global:
        features.append("全局安装 (-g)")
    if cls.supports_dev:
        features.append("开发依赖 (-D)")
    if cls.supports_trust:
        features.append("信任脚本 (--trust)")

    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    table.add_column(style="luna.label", no_wrap=True)
    table.add_column()

    table.add_row("名称", Text(cls.name, style="luna.pkg"))
    table.add_row("简介", Text(cls.summary, style="luna.desc"))
    table.add_row("分类", Text(categories, style="luna.accent"))
    table.add_row("可执行文件", Text(cls.executable, style="luna.version"))
    table.add_row(
        "路径",
        Text(path or "（未找到）", style="luna.accent" if path else "luna.warn"),
    )
    table.add_row("版本", Text(version or "-", style="luna.version"))
    table.add_row("状态", _status_text(cls, config, actual_default))
    table.add_row("支持操作", Text(capabilities or "-", style="luna.desc"))
    if cls.supports("cache_clean"):
        try:
            clean_commands = "、".join(command.render() for command in cls().cache_clean()) or "-"
        except LunaError:
            clean_commands = "-"
        table.add_row("缓存清理", Text(clean_commands, style="luna.desc"))
    else:
        table.add_row("缓存清理", Text("无内置清理命令", style="luna.desc"))
    table.add_row("特性", Text(" · ".join(features) or "无", style="luna.desc"))

    console.print(f"[luna.brand]{cls.name}[/] [luna.desc]管理器详情[/]")
    console.print(table)


def render_use_overview(config: Config) -> None:
    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    table.add_column(style="luna.label", no_wrap=True)
    table.add_column()

    default_text: Text
    if config.default:
        default_text = Text(config.default, style="luna.brand")
        default_text.append("（来自配置）", style="luna.desc")
    else:
        try:
            detected = resolve_default()
            default_text = Text(detected, style="luna.brand")
            default_text.append("（自动探测）", style="luna.desc")
        except LunaError:
            default_text = Text("未找到可用的包管理器", style="luna.warn")

    table.add_row("默认管理器", default_text)
    enabled_text = (
        Text(", ".join(config.enabled), style="luna.accent") if config.enabled else Text("（无）", style="luna.desc")
    )
    table.add_row("已纳入", enabled_text)

    console.print("[luna.brand]当前配置[/]")
    console.print(table)
    info("使用 [luna.pkg]luna use <管理器>[/] 纳入并设为默认；[luna.pkg]luna managers[/] 查看所有管理器。")


def register(app: typer.Typer) -> None:
    @add_command(app, "use", ())
    def use_cmd(
        name: Annotated[
            str | None,
            typer.Argument(
                help="要纳入并设为默认的包管理器；不填则显示当前配置",
                autocompletion=complete_manager,
            ),
        ] = None,
        list_all: Annotated[
            bool,
            typer.Option("-l", "--list", help="列出所有支持的包管理器及状态"),
        ] = False,
        no_default: Annotated[
            bool,
            typer.Option("--no-default", help="只纳入，不设为默认"),
        ] = False,
        remove: Annotated[
            bool,
            typer.Option("-r", "--remove", help="将管理器从 luna 中移除"),
        ] = False,
    ) -> None:
        """将包管理器纳入 luna 并设为默认，或查看当前配置。

        [dim]示例：[/dim]
        [luna.pkg]luna use pacman[/]          纳入 pacman 并设为默认
        [luna.pkg]luna use bun --no-default[/] 只纳入 bun
        [luna.pkg]luna use --remove bun[/]    移除 bun
        [luna.pkg]luna use --list[/]          查看所有管理器
        """
        if list_all:
            if name is not None or remove or no_default:
                raise LunaError("--list 不能和包管理器名称、--remove 或 --no-default 同时使用。")
            render_managers_table()
            return
        if remove and no_default:
            raise LunaError("--remove 和 --no-default 不能同时使用。")

        config = load_config()
        if name is None:
            if remove or no_default:
                raise LunaError("请指定要操作的管理器，例如：luna use bun")
            render_use_overview(config)
            return

        cls = resolve_manager(name)

        if remove:
            if cls.name not in config.enabled and config.default != cls.name:
                info(f"{cls.name} 尚未纳入 luna。")
                return
            config.disable(cls.name)
            save_config(config)
            success(f"已将 {cls.name} 从 luna 中移除。")
            if config.default is None:
                info("当前没有默认管理器，下次使用时会自动探测。")
            return

        if not cls.available():
            raise LunaError(f"未检测到 {cls.name}（找不到命令 {cls.executable}），请先安装它。")

        was_enabled = cls.name in config.enabled
        config.enable(cls.name)
        if not no_default or not config.default:
            config.default = cls.name
            set_default = True
        else:
            set_default = False
        save_config(config)

        if set_default:
            if was_enabled:
                success(f"已将默认包管理器切换为 {cls.name}。")
            else:
                success(f"已纳入 {cls.name}，并设为默认包管理器。")
        else:
            success(f"已将 {cls.name} 纳入 luna（默认管理器保持不变）。")

    @add_command(app, "managers", ("m",))
    def managers_cmd(
        name: Annotated[
            str | None,
            typer.Argument(
                help="要查看详情的管理器名称；不填则列出全部管理器",
                autocompletion=complete_manager,
            ),
        ] = None,
        refresh: Annotated[
            bool,
            typer.Option("--refresh", help="忽略版本缓存，重新探测管理器版本"),
        ] = False,
    ) -> None:
        """列出所有支持的包管理器及状态，或查看单个管理器的详细信息。"""
        if name:
            render_manager_detail(name, refresh=refresh)
        else:
            render_managers_table(refresh=refresh)
