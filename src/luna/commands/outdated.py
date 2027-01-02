"""outdated 命令：检查可升级的包。"""

from __future__ import annotations

import shlex
from datetime import datetime
from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.commands._helpers import (
    add_command,
    complete_manager,
    complete_outdated_package,
    ready_manager,
)
from luna.config import load_config
from luna.errors import LunaError
from luna.ignore import describe_ignored, parse_ignore_rules, split_ignored
from luna.models import OutdatedPackage
from luna.probe import (
    available_classes,
    read_outdated_cache,
    write_outdated_cache,
)
from luna.refresh import collect_outdated
from luna.registry import all_managers, resolve_default, resolve_manager
from luna.theme import console, info, warn


def _format_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")


def render_outdated(
    rows: list[tuple[str, OutdatedPackage]],
    *,
    show_manager: bool,
    checked: list[str] | None = None,
    cache_time: float | None = None,
    ignored: list[tuple[str, OutdatedPackage]] | None = None,
) -> None:
    if cache_time is not None:
        info(f"使用缓存结果（检查于 {_format_time(cache_time)}），运行 luna outdated 可实时刷新。")

    ignored = ignored or []
    ignored_note = (
        f"（已忽略 {len(ignored)} 个可升级包：{describe_ignored(ignored)}）"
        if ignored
        else ""
    )

    if not rows:
        if show_manager:
            names = f"（{'、'.join(checked)}）" if checked else ""
            info(f"所有已检查的包管理器都是最新的{names}{ignored_note}。")
        else:
            info(f"没有可升级的包，已经是最新版本{ignored_note}。")
        return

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
    table.add_column("CURRENT", no_wrap=True)
    table.add_column("LATEST", no_wrap=True)
    table.add_column("EXTRA", overflow="ellipsis", max_width=48)

    for manager_name, item in rows:
        cells: list[Text] = []
        if show_manager:
            cells.append(Text(manager_name, style="luna.manager"))
        cells.extend(
            [
                Text(item.name, style="luna.pkg"),
                Text(item.current or "-", style="luna.version"),
                Text(item.latest or "-", style="luna.ok"),
                Text(item.extra or "-", style="luna.desc"),
            ]
        )
        table.add_row(*cells)

    console.print(table)

    example_manager, example_package = rows[0]
    example = f"luna upgrade -m {example_manager} {shlex.quote(example_package.name)}"
    if show_manager and checked is not None:
        info(
            f"已检查 {len(checked)} 个管理器（{'、'.join(checked)}），共 {len(rows)} 个可升级的包。"
            f"升级示例：{example}"
        )
    else:
        info(f"共 {len(rows)} 个可升级的包，升级示例：{example}（也可以运行 luna upgrade 升级全部）。")
    if ignored:
        info(f"已忽略 {len(ignored)} 个可升级包：{describe_ignored(ignored)}。")


def register(app: typer.Typer) -> None:
    @add_command(app, "outdated", ("old",))
    def outdated_cmd(
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", autocompletion=complete_manager, help="指定包管理器（默认使用当前默认管理器）"),
        ] = None,
        all_managers_flag: Annotated[
            bool,
            typer.Option("--all", help="检查所有可用且支持检查更新的包管理器"),
        ] = False,
        cached: Annotated[
            bool,
            typer.Option("--cached", help="使用本地缓存的结果而不实时检查"),
        ] = False,
        ignore: Annotated[
            list[str] | None,
            typer.Option(
                "-i",
                "--ignore",
                help="本次忽略指定包（包名 或 管理器:包名，可重复；可配合 --cached）",
                autocompletion=complete_outdated_package,
            ),
        ] = None,
    ) -> None:
        """检查可升级的包。

        支持检查更新的管理器：pacman、paru、yay、apt、brew、npm、bun、uv、mise。
        具体能列出多少更新取决于管理器自身的元数据是否已刷新。

        [dim]示例：[/dim]
        [luna.pkg]luna outdated[/] — 检查默认管理器
        [luna.pkg]luna outdated -m npm[/] — 检查 npm 全局包
        [luna.pkg]luna outdated --all[/] — 检查所有可用的管理器
        [luna.pkg]luna outdated --cached[/] — 查看最近一次缓存的结果
        [luna.pkg]luna outdated -m uv --ignore luna[/] — 本次忽略 uv 的 luna 包
        [luna.pkg]luna config add outdated_ignore uv:luna[/] — 永久忽略指定包
        """
        if all_managers_flag and manager:
            raise LunaError("--all 和 --manager 不能同时使用。")

        rules = list(load_config().outdated_ignore)
        for rule in parse_ignore_rules(ignore or []):
            if rule not in rules:
                rules.append(rule)

        if cached:
            cached_result = read_outdated_cache()
            if cached_result is None:
                info("还没有缓存的更新检查结果，先运行 luna outdated 或 luna daemon start。")
                return
            cache_time, cached_managers = cached_result
            if all_managers_flag:
                checked = list(cached_managers)
                if not checked:
                    info("缓存里还没有任何更新检查结果，先运行 luna outdated --all。")
                    return
                filtered, ignored_rows = split_ignored(cached_managers, rules)
                rows: list[tuple[str, OutdatedPackage]] = [
                    (name, item)
                    for name in checked
                    for item in filtered.get(name, [])
                ]
                render_outdated(
                    rows,
                    show_manager=True,
                    checked=checked,
                    cache_time=cache_time,
                    ignored=ignored_rows,
                )
                return
            name = resolve_manager(manager).name if manager else resolve_default()
            if name not in cached_managers:
                info(f"缓存中没有 {name} 的检查结果，请先运行 luna outdated -m {name}。")
                return
            filtered, ignored_rows = split_ignored({name: cached_managers[name]}, rules)
            rows = [(name, item) for item in filtered[name]]
            render_outdated(
                rows,
                show_manager=False,
                cache_time=cache_time,
                ignored=ignored_rows,
            )
            return

        if all_managers_flag:
            targets = [cls for cls in available_classes() if cls.supports("outdated")]
            if not targets:
                raise LunaError("没有可用的、支持检查更新的包管理器。")
            results, failures = collect_outdated(targets)
            if results:
                write_outdated_cache(results, merge=True)
            for failed_name, reason in failures.items():
                warn(f"{failed_name} 检查失败，已跳过：{reason}")
            if not results:
                raise LunaError("所有管理器都没有返回更新检查结果。")
            checked = list(results)
            filtered, ignored_rows = split_ignored(results, rules)
            rows = [
                (name, item) for name in checked for item in filtered.get(name, [])
            ]
            render_outdated(
                rows,
                show_manager=True,
                checked=checked,
                ignored=ignored_rows,
            )
            return

        name = resolve_manager(manager).name if manager else resolve_default()
        mgr = ready_manager(name)
        if not mgr.supports("outdated"):
            supported = [m.name for m in all_managers() if m.supports("outdated")]
            raise LunaError(f"{mgr.name} 不支持检查可升级的包（支持：{', '.join(supported)}）")
        results, failures = collect_outdated([type(mgr)])
        if mgr.name in failures:
            warn(f"{mgr.name} 检查失败：{failures[mgr.name]}")
            return
        write_outdated_cache(results, merge=True)
        filtered, ignored_rows = split_ignored({mgr.name: results.get(mgr.name, [])}, rules)
        rows = [(mgr.name, item) for item in filtered[mgr.name]]
        render_outdated(rows, show_manager=False, ignored=ignored_rows)
