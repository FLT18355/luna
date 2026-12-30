"""search 命令。"""

from __future__ import annotations

from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.cache import read_search_cache, write_search_cache
from luna.commands._helpers import add_command, ready_manager
from luna.config import load_config
from luna.errors import LunaError
from luna.models import SearchResult
from luna.registry import all_managers, resolve_default, resolve_manager
from luna.theme import console, info


def render_search_results(results: list[SearchResult], manager_name: str, *, cached: bool, limit: int) -> None:
    total = len(results)
    shown = results if limit <= 0 else results[:limit]

    table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="luna.manager",
        padding=(0, 1),
        expand=False,
    )
    table.add_column("PACKAGE", no_wrap=True)
    table.add_column("VERSION", no_wrap=True)
    table.add_column("SOURCE", no_wrap=True)
    table.add_column("DESCRIPTION", overflow="ellipsis", max_width=64)

    for item in shown:
        table.add_row(
            Text(item.name, style="luna.pkg"),
            Text(item.version or "-", style="luna.version"),
            Text(item.source or manager_name, style="luna.desc"),
            Text(item.description or "-", style="luna.desc"),
        )

    console.print(table)

    notes: list[str] = []
    if limit > 0 and total > limit:
        notes.append(f"仅显示前 {limit} 条，共 {total} 条（用 --limit 0 查看全部）")
    if cached:
        notes.append("来自缓存，使用 --refresh 可强制重新搜索")
    if shown:
        notes.append(f"安装示例：luna i {manager_name}:{shown[0].name}")
    if notes:
        info(f"[luna.desc]{'；'.join(notes)}[/]")


def register(app: typer.Typer) -> None:
    @add_command(app, "search", ("s", "find"))
    def search_cmd(
        query: Annotated[list[str], typer.Argument(help="搜索关键词")] = [],
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", help="指定包管理器（默认使用当前默认管理器）"),
        ] = None,
        limit: Annotated[
            int | None,
            typer.Option("-n", "--limit", help="最多显示多少条结果，0 表示不限制（默认读取配置 search_limit）"),
        ] = None,
        refresh: Annotated[
            bool,
            typer.Option("--refresh", help="忽略缓存，重新搜索"),
        ] = False,
    ) -> None:
        """搜索包。搜索结果会缓存一小段时间，可以使用 --refresh 强制刷新。

        [dim]示例：[/dim]
        [luna.pkg]luna search ripgrep[/]
        [luna.pkg]luna s -m npm typescript[/]
        [luna.pkg]luna s -m cargo ripgrep --limit 10[/]
        """
        if not query:
            raise LunaError("请输入搜索关键词，例如：luna s ripgrep。")

        query_text = " ".join(query)
        name = resolve_manager(manager).name if manager else resolve_default()
        mgr = ready_manager(name)
        if not mgr.supports("search"):
            supported = [m.name for m in all_managers() if m.supports("search")]
            raise LunaError(f"{mgr.name} 不支持搜索（支持搜索的管理器：{', '.join(supported)}）")

        config = load_config()
        effective_limit = config.search_limit if limit is None else limit
        if effective_limit < 0:
            raise LunaError("--limit 不能是负数。")

        cached_results: list[SearchResult] | None = None
        if not refresh:
            cached_results = read_search_cache(mgr.name, query_text, config.search_cache_ttl)

        if cached_results is not None:
            results = cached_results
            from_cache = True
        else:
            results = mgr.search(query_text)
            if config.search_cache_ttl > 0:
                write_search_cache(mgr.name, query_text, results)
            from_cache = False

        if not results:
            info(f"没有找到与 [luna.pkg]{query_text}[/] 匹配的包（{mgr.name}）。")
            hints: list[str] = []
            if not refresh and config.search_cache_ttl > 0:
                hints.append("可以加 --refresh 重新搜索")
            alternative = next(
                (
                    cls.name
                    for cls in all_managers()
                    if cls.supports("search") and cls.name != mgr.name and cls.available()
                ),
                None,
            )
            if alternative:
                hints.append(f"或换一个管理器试试：luna s -m {alternative} {query_text}")
            if hints:
                info("；".join(hints) + "。")
            return

        console.print(
            f"[luna.desc]在[/] [luna.brand]{mgr.name}[/] [luna.desc]中搜索[/] [luna.pkg]{query_text}[/]"
            f"[luna.desc]：共 {len(results)} 条结果[/]"
        )
        render_search_results(results, mgr.name, cached=from_cache, limit=effective_limit)
