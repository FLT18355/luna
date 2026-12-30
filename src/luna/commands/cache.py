"""cache 命令组。"""

from __future__ import annotations

import time
from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.cache import (
    cache_stats,
    clear_cache,
    human_size,
    list_entries,
    search_cache_dir,
)
from luna.commands._helpers import add_command, ready_manager
from luna.config import load_config
from luna.errors import LunaError
from luna.paths import cache_dir
from luna.probe import outdated_info, versions_info
from luna.registry import all_managers, resolve_default
from luna.runner import execute
from luna.theme import console, info, success

cache_app = typer.Typer(
    help="管理 luna 的搜索缓存，或清理底层包管理器的缓存。",
    no_args_is_help=False,
    invoke_without_command=True,
    rich_markup_mode="rich",
)


def _format_age(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} 秒前"
    if seconds < 3600:
        return f"{seconds // 60} 分钟前"
    if seconds < 86400:
        return f"{seconds // 3600} 小时前"
    return f"{seconds // 86400} 天前"


def render_overview() -> None:
    entries = list_entries()
    count, total = cache_stats()
    search_size = sum(entry.size for entry in entries)
    config = load_config()
    ttl = config.search_cache_ttl

    version_count, version_checked = versions_info()
    outdated_managers, outdated_count, outdated_checked = outdated_info()

    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    table.add_column(style="luna.label", no_wrap=True)
    table.add_column()
    table.add_row("缓存目录", Text(str(cache_dir()), style="luna.accent"))
    table.add_row("缓存占用", Text(f"{count} 个文件，共 {human_size(total)}", style="luna.desc"))
    table.add_row("搜索缓存", Text(f"{len(entries)} 个条目，{human_size(search_size)}", style="luna.pink"))
    if version_checked is not None:
        version_text = f"{version_count} 个管理器，{_format_age(max(0, int(time.time() - version_checked)))}更新"
    else:
        version_text = "暂无（首次查看管理器版本时创建）"
    table.add_row("版本缓存", Text(version_text, style="luna.desc"))
    if outdated_checked is not None:
        outdated_text = (
            f"{outdated_managers} 个管理器共 {outdated_count} 个可升级包，"
            f"{_format_age(max(0, int(time.time() - outdated_checked)))}更新"
        )
    else:
        outdated_text = "暂无（运行 luna outdated 后创建）"
    table.add_row("更新检查缓存", Text(outdated_text, style="luna.desc"))
    table.add_row(
        "缓存有效期",
        Text(f"{ttl} 秒" if ttl > 0 else "已禁用", style="luna.desc"),
    )

    console.print("[luna.brand]luna 缓存[/]")
    console.print(table)
    if not entries:
        info("搜索缓存为空。")
    else:
        info("使用 [luna.pkg]luna cache list[/] 查看搜索缓存，[luna.pkg]luna cache clear[/] 清空全部 luna 缓存。")


@cache_app.callback(invoke_without_command=True)
def cache_root(ctx: typer.Context) -> None:
    """不带子命令时显示缓存概况。"""
    if ctx.invoked_subcommand is None:
        render_overview()


@add_command(cache_app, "list", ("ls",))
def cache_list_cmd() -> None:
    """列出 luna 的搜索缓存条目。"""
    entries = list_entries()
    if not entries:
        info("搜索缓存为空。")
        return

    table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="luna.manager",
        padding=(0, 1),
        expand=False,
    )
    table.add_column("MANAGER", no_wrap=True)
    table.add_column("QUERY", no_wrap=True)
    table.add_column("RESULTS", justify="right", no_wrap=True)
    table.add_column("AGE", no_wrap=True)
    table.add_column("SIZE", justify="right", no_wrap=True)

    entries.sort(key=lambda entry: entry.created, reverse=True)
    for entry in entries:
        table.add_row(
            Text(entry.manager, style="luna.manager"),
            Text(entry.query, style="luna.pkg"),
            str(entry.results),
            Text(_format_age(entry.age), style="luna.desc"),
            Text(human_size(entry.size), style="luna.desc"),
        )
    console.print(table)


@add_command(cache_app, "clear", ("clean", "rm"))
def cache_clear_cmd() -> None:
    """清空 luna 自己的全部缓存（搜索、版本与更新检查缓存）。"""
    count, freed = clear_cache()
    if count == 0:
        info("缓存已经是空的。")
        return
    success(f"已清除 {count} 个缓存文件，释放 {human_size(freed)}。")


@cache_app.command("path")
def cache_path_cmd() -> None:
    """显示缓存目录的路径（方便脚本使用）。"""
    typer.echo(str(search_cache_dir()))


@cache_app.command("purge")
def cache_purge_cmd(
    managers: Annotated[
        list[str],
        typer.Argument(help="要清理缓存的管理器（不填则使用默认管理器）"),
    ] = [],
    yes: Annotated[
        bool,
        typer.Option("-y", "--yes", help="自动确认，不进行交互询问"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将要执行的命令，不实际运行"),
    ] = False,
) -> None:
    """调用底层包管理器清理它的包缓存（如 pacman -Sc）。

    [dim]示例：[/dim]
    [luna.pkg]luna cache purge pacman[/]
    [luna.pkg]luna cache purge pacman bun[/]
    """
    names = managers or [resolve_default()]
    targets = []
    for name in names:
        mgr = ready_manager(name)
        if not mgr.supports("cache_clean"):
            supported = [m.name for m in all_managers() if m.supports("cache_clean")]
            raise LunaError(f"{mgr.name} 不支持清理缓存（支持：{', '.join(supported)}）")
        targets.append(mgr)

    pending = []
    for mgr in targets:
        pending.extend(mgr.cache_clean())
    yes = yes or load_config().auto_confirm
    execute(pending, dry_run=dry_run, ask=not yes)
