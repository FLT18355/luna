"""config 命令组。"""

from __future__ import annotations

from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.config import (
    BOOL_KEYS,
    CONFIG_KEYS,
    INT_KEYS,
    SETTABLE_KEYS,
    config_path,
    config_value,
    load_config,
    normalize_config_key,
    parse_bool,
    save_config,
)
from luna.commands._helpers import (
    complete_config_key,
    complete_config_list_key,
    complete_config_set_key,
    complete_config_value,
    complete_ignore_rule,
    complete_outdated_package,
)
from luna.errors import LunaError
from luna.ignore import parse_ignore_rules
from luna.registry import resolve_default, resolve_manager
from luna.theme import console, info, success, warn

config_app = typer.Typer(
    help="查看和修改 luna 的配置。",
    no_args_is_help=False,
    invoke_without_command=True,
    rich_markup_mode="rich",
)


def _on_off(value: bool) -> str:
    return "开启" if value else "关闭"


def render_config() -> None:
    config = load_config()
    path = config_path()

    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    table.add_column(style="luna.label", no_wrap=True)
    table.add_column()

    path_text = Text(str(path), style="luna.accent")
    path_text.append("（已创建）" if path.exists() else "（尚未创建）", style="luna.desc")
    table.add_row("配置文件", path_text)

    if config.default:
        default_text = Text(config.default, style="luna.brand")
        default_text.append("（来自配置）", style="luna.desc")
    else:
        try:
            default_text = Text(resolve_default(), style="luna.brand")
            default_text.append("（自动探测）", style="luna.desc")
        except LunaError:
            default_text = Text("未设置", style="luna.warn")
    table.add_row("默认管理器", default_text)

    enabled_text = (
        Text(", ".join(config.enabled), style="luna.accent") if config.enabled else Text("（无）", style="luna.desc")
    )
    table.add_row("已纳入管理器", enabled_text)
    table.add_row(
        "搜索缓存有效期",
        Text(f"{config.search_cache_ttl} 秒" if config.search_cache_ttl > 0 else "已禁用", style="luna.desc"),
    )
    table.add_row(
        "搜索结果上限",
        Text(f"{config.search_limit} 条" if config.search_limit > 0 else "不限制", style="luna.desc"),
    )
    table.add_row(
        "搜索超时",
        Text(
            f"{config.search_timeout} 秒" if config.search_timeout > 0 else "不限制",
            style="luna.desc",
        ),
    )
    table.add_row(
        "更新检查超时",
        Text(
            f"{config.outdated_timeout} 秒" if config.outdated_timeout > 0 else "不限制",
            style="luna.desc",
        ),
    )
    ignore_text = (
        Text(", ".join(config.outdated_ignore), style="luna.pink")
        if config.outdated_ignore
        else Text("（无）", style="luna.desc")
    )
    table.add_row("忽略更新的包", ignore_text)
    table.add_row("自动确认", Text(_on_off(config.auto_confirm), style="luna.desc"))
    table.add_row("记录操作历史", Text(_on_off(config.history_enabled), style="luna.desc"))

    console.print("[luna.brand]luna 配置[/]")
    console.print(table)
    info(
        "可修改："
        + "、".join(key for key in SETTABLE_KEYS)
        + "；enabled 请用 luna use 管理。"
    )


@config_app.callback(invoke_without_command=True)
def config_root(ctx: typer.Context) -> None:
    """不带子命令时显示当前配置。"""
    if ctx.invoked_subcommand is None:
        render_config()


@config_app.command("get")
def config_get_cmd(
    key: Annotated[
        str,
        typer.Argument(
            help="配置项名称：" + " / ".join(CONFIG_KEYS),
            autocompletion=complete_config_key,
        ),
    ],
) -> None:
    """读取配置项（纯文本输出，方便脚本使用）。"""
    config = load_config()
    typer.echo(config_value(config, key))


@config_app.command("set")
def config_set_cmd(
    key: Annotated[
        str,
        typer.Argument(
            help="配置项名称：" + " / ".join(SETTABLE_KEYS),
            autocompletion=complete_config_set_key,
        ),
    ],
    value: Annotated[str, typer.Argument(help="配置值", autocompletion=complete_config_value)],
) -> None:
    """修改配置项。

    [dim]示例：[/dim]
    [luna.pkg]luna config set default pacman[/]
    [luna.pkg]luna config set search_cache_ttl 300[/]
    [luna.pkg]luna config set search_limit 20[/]
    [luna.pkg]luna config set search_timeout 20[/]
    [luna.pkg]luna config set outdated_timeout 30[/]
    [luna.pkg]luna config set outdated_ignore uv:luna,npm:typescript[/]
    [luna.pkg]luna config set auto_confirm true[/]

    配置项也可以带上 settings. 前缀（如 settings.search_limit）。
    outdated_ignore 用逗号分隔，空字符串表示清空；也可以使用 luna config add / remove 增减。
    """
    key = normalize_config_key(key)
    config = load_config()

    if key == "default":
        cls = resolve_manager(value)
        config.default = cls.name
        config.enable(cls.name)
        save_config(config)
        success(f"默认包管理器已设置为 {cls.name}。")
        if not cls.available():
            warn(f"当前未检测到 {cls.name}（找不到命令 {cls.executable}），安装后即可使用。")
    elif key in INT_KEYS:
        try:
            number = int(value)
        except ValueError as exc:
            raise LunaError(f"{key} 必须是非负整数。") from exc
        if number < 0:
            raise LunaError(f"{key} 必须是非负整数。")
        setattr(config, key, number)
        save_config(config)
        if key == "search_cache_ttl":
            success(f"搜索缓存有效期已设置为 {number} 秒。")
        elif key == "search_limit":
            message = f"搜索结果上限已设置为 {number} 条。"
            success(message if number > 0 else "搜索结果上限已设置为不限制。")
        elif key == "search_timeout":
            message = f"搜索超时已设置为 {number} 秒。"
            success(message if number > 0 else "搜索超时已设置为不限制。")
        else:
            message = f"更新检查超时已设置为 {number} 秒。"
            success(message if number > 0 else "更新检查超时已设置为不限制。")
    elif key == "outdated_ignore":
        rules = parse_ignore_rules(value)
        config.outdated_ignore = rules
        save_config(config)
        if rules:
            success(f"已忽略更新检查中的 {len(rules)} 条规则：{', '.join(rules)}")
        else:
            success("已清空更新检查的忽略列表。")
    elif key in BOOL_KEYS:
        flag = parse_bool(value)
        setattr(config, key, flag)
        save_config(config)
        label = "自动确认" if key == "auto_confirm" else "记录操作历史"
        success(f"{label}已{_on_off(flag)}。")
    elif key == "enabled":
        raise LunaError("enabled 请通过 luna use <管理器> 管理。")
    else:
        import difflib

        matches = difflib.get_close_matches(key, CONFIG_KEYS, n=1, cutoff=0.6)
        hint = f"，你是不是想输入 {matches[0]}？" if matches else ""
        raise LunaError(f"未知的配置项：{key}{hint}（支持：{', '.join(SETTABLE_KEYS)}）")


def _update_ignore_list(values: list[str], *, add: bool) -> None:
    rules = parse_ignore_rules(values)
    if not rules:
        raise LunaError("请至少提供一个忽略规则，例如 uv:luna。")
    config = load_config()
    changed: list[str] = []
    if add:
        for rule in rules:
            if rule not in config.outdated_ignore:
                config.outdated_ignore.append(rule)
                changed.append(rule)
        if not changed:
            info("这些规则已经在忽略列表里了。")
            return
        save_config(config)
        success(f"已添加忽略规则：{', '.join(changed)}")
    else:
        for rule in rules:
            if rule in config.outdated_ignore:
                config.outdated_ignore.remove(rule)
                changed.append(rule)
        if not changed:
            info("忽略列表里没有这些规则。")
            return
        save_config(config)
        success(f"已移除忽略规则：{', '.join(changed)}")


@config_app.command("add")
def config_add_cmd(
    key: Annotated[
        str,
        typer.Argument(
            help="列表型配置项（目前支持 outdated_ignore）",
            autocompletion=complete_config_list_key,
        ),
    ],
    values: Annotated[
        list[str],
        typer.Argument(help="要添加的值，可提供多个或用逗号分隔", autocompletion=complete_outdated_package),
    ],
) -> None:
    """向列表型配置项添加值。

    [dim]示例：[/dim]
    [luna.pkg]luna config add outdated_ignore uv:luna[/]
    [luna.pkg]luna config add outdated_ignore npm:typescript npm:@types/*[/]
    """
    key = normalize_config_key(key)
    if key != "outdated_ignore":
        raise LunaError("目前只能向 outdated_ignore 添加值；enabled 请通过 luna use 管理。")
    _update_ignore_list(values, add=True)


@config_app.command("remove")
def config_remove_cmd(
    key: Annotated[
        str,
        typer.Argument(
            help="列表型配置项（目前支持 outdated_ignore）",
            autocompletion=complete_config_list_key,
        ),
    ],
    values: Annotated[
        list[str],
        typer.Argument(help="要移除的值，可提供多个或用逗号分隔", autocompletion=complete_ignore_rule),
    ],
) -> None:
    """从列表型配置项移除值。

    [dim]示例：[/dim]
    [luna.pkg]luna config remove outdated_ignore uv:luna[/]
    """
    key = normalize_config_key(key)
    if key != "outdated_ignore":
        raise LunaError("目前只能从 outdated_ignore 移除值；enabled 请通过 luna use 管理。")
    _update_ignore_list(values, add=False)


@config_app.command("path")
def config_path_cmd() -> None:
    """显示配置文件的路径（方便脚本使用）。"""
    typer.echo(str(config_path()))
