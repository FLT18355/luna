"""search 命令。"""

from __future__ import annotations

import shlex
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.cache import read_search_cache, write_search_cache
from luna.commands._helpers import add_command, ready_manager
from luna.config import Config, load_config
from luna.errors import LunaError
from luna.models import SearchResult
from luna.probe import available_classes
from luna.registry import all_managers, resolve_default, resolve_manager
from luna.theme import console, info, warn


@dataclass
class SearchOutcome:
    """单个管理器的搜索（或缓存）结果。"""

    manager: str
    results: list[SearchResult] = field(default_factory=list)
    cached: bool = False
    error: str | None = None


def _search_manager(name: str, query_text: str, *, refresh: bool, ttl: int) -> SearchOutcome:
    """搜索单个管理器，优先读取未过期的缓存，实时搜索后写回缓存。"""
    mgr = ready_manager(name)
    if not refresh:
        cached_results = read_search_cache(mgr.name, query_text, ttl)
        if cached_results is not None:
            return SearchOutcome(mgr.name, cached_results, cached=True)

    results = mgr.search(query_text)
    if ttl > 0:
        write_search_cache(mgr.name, query_text, results)
    return SearchOutcome(mgr.name, results, cached=False)


def render_search_results(
    rows: list[tuple[str, SearchResult]],
    *,
    show_manager: bool,
    limit: int,
    cached_managers: list[str] | None = None,
) -> None:
    total = len(rows)
    if limit <= 0:
        shown_rows = rows
        truncated = False
    elif show_manager:
        # --all 时限制每个管理器的显示数量，避免靠前的管理器占满整个表格
        shown_rows = []
        truncated = False
        counts: dict[str, int] = {}
        for manager_name, item in rows:
            count = counts.get(manager_name, 0)
            if count >= limit:
                truncated = True
                continue
            counts[manager_name] = count + 1
            shown_rows.append((manager_name, item))
    else:
        shown_rows = rows[:limit]
        truncated = total > limit

    table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="luna.manager",
        padding=(0, 1),
        expand=False,
    )
    if show_manager:
        table.add_column("MANAGER", no_wrap=True)
    table.add_column("PACKAGE", no_wrap=True)
    table.add_column("VERSION", no_wrap=True)
    table.add_column("SOURCE", no_wrap=True)
    table.add_column("DESCRIPTION", overflow="ellipsis", max_width=64)

    for manager_name, item in shown_rows:
        cells: list[Text] = []
        if show_manager:
            cells.append(Text(manager_name, style="luna.manager"))
        cells.extend(
            [
                Text(item.name, style="luna.pkg"),
                Text(item.version or "-", style="luna.version"),
                Text(item.source or manager_name, style="luna.desc"),
                Text(item.description or "-", style="luna.desc"),
            ]
        )
        table.add_row(*cells)

    console.print(table)

    notes: list[str] = []
    if truncated:
        if show_manager:
            notes.append(f"每个管理器仅显示前 {limit} 条，共 {total} 条（用 --limit 0 查看全部）")
        else:
            notes.append(f"仅显示前 {limit} 条，共 {total} 条（用 --limit 0 查看全部）")
    if cached_managers:
        if len(cached_managers) == 1:
            notes.append("来自缓存，使用 --refresh 可强制重新搜索")
        else:
            notes.append(
                f"以下管理器的结果来自缓存：{'、'.join(cached_managers)}；使用 --refresh 可强制重新搜索"
            )
    if shown_rows:
        example_manager, example_item = shown_rows[0]
        notes.append(f"安装示例：luna i {example_manager}:{example_item.name}")
    if notes:
        info(f"[luna.desc]{'；'.join(notes)}[/]")


def _search_all(
    query_text: str,
    *,
    refresh: bool,
    config: Config,
) -> list[SearchOutcome]:
    """并发搜索所有当前可用且支持搜索的管理器。"""
    targets = [cls for cls in available_classes() if cls.supports("search")]
    if not targets:
        raise LunaError("没有可用的、支持搜索的包管理器。")

    ttl = config.search_cache_ttl

    def task(cls: type) -> SearchOutcome:
        try:
            return _search_manager(cls.name, query_text, refresh=refresh, ttl=ttl)
        except Exception as exc:  # noqa: BLE001 - 单个管理器失败不应影响其余结果
            reason = str(exc) or type(exc).__name__
            return SearchOutcome(cls.name, error=reason)

    workers = min(8, len(targets))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(task, targets))


def register(app: typer.Typer) -> None:
    @add_command(app, "search", ("s", "find"))
    def search_cmd(
        query: Annotated[list[str], typer.Argument(help="搜索关键词")] = [],
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", help="指定包管理器（默认使用当前默认管理器）"),
        ] = None,
        all_managers_flag: Annotated[
            bool,
            typer.Option("--all", help="搜索所有当前可用且支持搜索的包管理器"),
        ] = False,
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
        [luna.pkg]luna s --all ripgrep[/]
        [luna.pkg]luna s -m cargo ripgrep --limit 10[/]
        """
        if not query:
            raise LunaError("请输入搜索关键词，例如：luna s ripgrep。")
        if all_managers_flag and manager:
            raise LunaError("--all 和 --manager 不能同时使用。")

        query_text = " ".join(query)
        config = load_config()
        effective_limit = config.search_limit if limit is None else limit
        if effective_limit < 0:
            raise LunaError("--limit 不能是负数。")

        if all_managers_flag:
            outcomes = _search_all(query_text, refresh=refresh, config=config)
            failures = [outcome for outcome in outcomes if outcome.error]
            for outcome in failures:
                warn(f"{outcome.manager} 搜索失败，已跳过：{outcome.error}")
            succeeded = [outcome for outcome in outcomes if not outcome.error]
            if not succeeded:
                raise LunaError("所有可用管理器都搜索失败了。")

            rows = [
                (outcome.manager, item)
                for outcome in succeeded
                for item in outcome.results
            ]
            console.print(
                f"[luna.desc]在[/] [luna.brand]{len(succeeded)}[/] [luna.desc]个管理器中搜索[/] "
                f"[luna.pkg]{query_text}[/][luna.desc]：共 {len(rows)} 条结果[/]"
            )
            if not rows:
                info(f"没有找到与 [luna.pkg]{query_text}[/] 匹配的包。")
                if not refresh and config.search_cache_ttl > 0:
                    info("可以加 --refresh 重新搜索。")
                return

            cached_managers = [outcome.manager for outcome in succeeded if outcome.cached]
            render_search_results(
                rows,
                show_manager=True,
                limit=effective_limit,
                cached_managers=cached_managers,
            )
            return

        name = resolve_manager(manager).name if manager else resolve_default()
        mgr = ready_manager(name)
        if not mgr.supports("search"):
            supported = [m.name for m in all_managers() if m.supports("search")]
            raise LunaError(f"{mgr.name} 不支持搜索（支持搜索的管理器：{', '.join(supported)}）")

        outcome = _search_manager(
            name,
            query_text,
            refresh=refresh,
            ttl=config.search_cache_ttl,
        )
        results = outcome.results
        from_cache = outcome.cached

        if not results:
            info(f"没有找到与 [luna.pkg]{query_text}[/] 匹配的包（{mgr.name}）。")
            hints: list[str] = []
            if not refresh and config.search_cache_ttl > 0:
                hints.append("可以加 --refresh 重新搜索")
            searchable = [
                cls.name
                for cls in all_managers()
                if cls.supports("search") and cls.name != mgr.name and cls.available()
            ]
            if searchable:
                hints.append(f"或使用 luna s --all {shlex.quote(query_text)} 搜索所有可用管理器")
            if hints:
                info("；".join(hints) + "。")
            return

        console.print(
            f"[luna.desc]在[/] [luna.brand]{mgr.name}[/] [luna.desc]中搜索[/] [luna.pkg]{query_text}[/]"
            f"[luna.desc]：共 {len(results)} 条结果[/]"
        )
        render_search_results(
            [(mgr.name, item) for item in results],
            show_manager=False,
            limit=effective_limit,
            cached_managers=[mgr.name] if from_cache else None,
        )
