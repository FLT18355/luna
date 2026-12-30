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
from luna.catalog import MANAGER_NAME_TO_MODULE
from luna.commands._helpers import add_command, ready_manager
from luna.config import load_config
from luna.daemon import status as daemon_status
from luna.errors import LunaError
from luna.paths import cache_dir
from luna.probe import available_map, outdated_info, versions_info
from luna.registry import all_managers, get_manager
from luna.runner import execute
from luna.theme import console, info, success

cache_app = typer.Typer(
    help="管理 luna 自身的缓存，以及所有包管理器各自的缓存清理。",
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
    daemon = daemon_status()
    available = available_map()
    managers = all_managers()
    cache_managers = [cls for cls in managers if cls.supports("cache_clean")]
    available_cache_names = [
        cls.name for cls in cache_managers if available.get(cls.name)
    ]
    unsupported_available = [
        cls.name
        for cls in managers
        if available.get(cls.name) and not cls.supports("cache_clean")
    ]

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
    if daemon.running and daemon.pid is not None:
        daemon_text = Text("运行中", style="luna.ok")
        daemon_text.append(f"（PID {daemon.pid}）", style="luna.desc")
    else:
        daemon_text = Text("未运行（可选：luna daemon start）", style="luna.desc")
    table.add_row("后台刷新", daemon_text)
    table.add_row(
        "缓存有效期",
        Text(f"{ttl} 秒" if ttl > 0 else "已禁用", style="luna.desc"),
    )

    console.print("[luna.brand]luna 缓存[/]")
    console.print(table)

    manager_table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    manager_table.add_column(style="luna.label", no_wrap=True)
    manager_table.add_column()
    manager_table.add_row(
        "支持清理",
        Text(
            f"{len(cache_managers)} 个内置管理器支持，当前可用 {len(available_cache_names)} 个",
            style="luna.desc",
        ),
    )
    manager_table.add_row(
        "可清理管理器",
        Text(
            ", ".join(available_cache_names) or "（无）",
            style="luna.accent" if available_cache_names else "luna.desc",
        ),
    )
    if unsupported_available:
        manager_table.add_row(
            "无内置清理",
            Text(
                f"{', '.join(unsupported_available)}（这些包管理器没有可用的内置缓存清理命令）",
                style="luna.desc",
            ),
        )
    manager_table.add_row(
        "清理方式",
        Text("luna cache purge 清理全部可用管理器；也可指定：luna cache purge pacman uv", style="luna.desc"),
    )

    console.print()
    console.print("[luna.brand]包管理器缓存[/]")
    console.print(manager_table)
    if not entries:
        info("搜索缓存为空，运行 luna search 后会自动生成。")
    info(
        "使用 [luna.pkg]luna cache list[/] 查看搜索缓存，"
        "[luna.pkg]luna cache clear[/] 清空 luna 自身缓存，"
        "[luna.pkg]luna cache purge[/] 清理包管理器缓存。"
    )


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
        info("搜索缓存为空，运行 luna search 后会自动生成。")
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
    """清空 luna 自己的全部缓存（搜索、探测、版本与更新检查缓存）。"""
    count, freed = clear_cache()
    if count == 0:
        info("缓存已经是空的。")
        return
    success(f"已清除 {count} 个缓存文件，释放 {human_size(freed)}。")


@cache_app.command("path")
def cache_path_cmd() -> None:
    """显示 luna 搜索缓存目录的路径（方便脚本使用）。"""
    typer.echo(str(search_cache_dir()))


@cache_app.command("purge")
def cache_purge_cmd(
    managers: Annotated[
        list[str],
        typer.Argument(help="要清理缓存的包管理器；不填则清理所有可用且支持清理缓存的管理器"),
    ] = [],
    all_flag: Annotated[
        bool,
        typer.Option("--all", help="清理所有可用且支持清理缓存的包管理器"),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option("-y", "--yes", help="自动确认，不进行交互询问"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将要执行的命令，不实际运行"),
    ] = False,
) -> None:
    """调用各个包管理器自己的缓存清理命令（如 pacman -Sc、uv cache clean）。

    不指定管理器或使用 --all 时，会清理所有当前可用且支持清理缓存的包管理器。

    [dim]示例：[/dim]
    [luna.pkg]luna cache purge[/] — 清理所有可用包管理器的缓存
    [luna.pkg]luna cache purge --all --dry-run[/] — 预览全部清理命令
    [luna.pkg]luna cache purge pacman uv[/] — 只清理 pacman 和 uv
    """
    if managers and all_flag:
        raise LunaError("--all 不能和指定的管理器同时使用。")

    targets = []
    if managers:
        seen: set[str] = set()
        for name in managers:
            mgr = ready_manager(name)
            if not mgr.supports("cache_clean"):
                supported = [m.name for m in all_managers() if m.supports("cache_clean")]
                raise LunaError(f"{mgr.name} 不支持清理缓存（支持：{', '.join(supported)}）")
            if mgr.name not in seen:
                seen.add(mgr.name)
                targets.append(mgr)
    else:
        from luna.probe import scan_available

        available = scan_available()
        for name in MANAGER_NAME_TO_MODULE:
            if not available.get(name):
                continue
            cls = get_manager(name)
            if cls is None or not cls.supports("cache_clean"):
                continue
            targets.append(cls())
        if not targets:
            info("没有可用的支持清理缓存的包管理器，运行 luna managers 查看可用管理器。")
            return

    pending = []
    for mgr in targets:
        pending.extend(mgr.cache_clean())
    if not pending:
        info("没有可清理的缓存命令。")
        return

    info(f"目标管理器：{'、'.join(mgr.name for mgr in targets)}")
    yes = yes or load_config().auto_confirm
    execute(pending, dry_run=dry_run, ask=not yes, continue_on_error=True)
