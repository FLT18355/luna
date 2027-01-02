"""list / info / which / stats 命令。"""

from __future__ import annotations

import json
import shlex
import shutil
from datetime import datetime
from typing import Annotated, Any

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.commands._helpers import (
    EXTRA_ARGS_CONTEXT,
    add_command,
    complete_manager,
    ready_manager,
    resolve_package_groups,
    split_passthrough,
)
from luna.config import load_config
from luna.errors import LunaError
from luna.ignore import is_ignored
from luna.probe import read_outdated_cache
from luna.registry import DETECTION_ORDER, all_managers, resolve_default, resolve_manager
from luna.runner import execute
from luna.theme import console, info, warn


def _manager_order(name: str) -> int:
    try:
        return DETECTION_ORDER.index(name)
    except ValueError:
        return len(DETECTION_ORDER)


def _available_list_classes() -> list[Any]:
    """返回当前可用且支持列出已安装包的管理器类，按探测顺序排列。"""
    return sorted(
        (cls for cls in all_managers() if cls.available() and cls.supports("list")),
        key=lambda cls: (_manager_order(cls.name), cls.name),
    )


def _list_targets(manager: str | None) -> list[Any]:
    """解析 --manager 或全部可列出的管理器实例。"""
    if manager:
        mgr = ready_manager(manager)
        if not mgr.supports("list"):
            supported = [m.name for m in all_managers() if m.supports("list")]
            raise LunaError(
                f"{mgr.name} 不支持列出已安装的包（支持：{', '.join(supported)}）"
            )
        return [mgr]
    return [cls() for cls in _available_list_classes()]


def register(app: typer.Typer) -> None:
    @add_command(app, "list", ("ls",))
    def list_cmd(
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", autocompletion=complete_manager, help="指定包管理器（默认使用当前默认管理器）"),
        ] = None,
    ) -> None:
        """列出已安装的包。"""
        name = resolve_manager(manager).name if manager else resolve_default()
        mgr = ready_manager(name)
        if not mgr.supports("list"):
            supported = [m.name for m in all_managers() if m.supports("list")]
            raise LunaError(f"{mgr.name} 不支持列出已安装的包（支持：{', '.join(supported)}）")

        packages = mgr.list_installed()
        if not packages:
            info(f"{mgr.name} 中没有已安装的包（可以用 luna i <包> 安装）。")
            return

        has_extra = any(package.extra for package in packages)
        table = Table(
            box=box.SIMPLE_HEAD,
            show_header=True,
            header_style="luna.manager",
            padding=(0, 1),
            expand=False,
        )
        table.add_column("PACKAGE", no_wrap=True)
        table.add_column("VERSION", no_wrap=True)
        if has_extra:
            table.add_column("EXTRA", overflow="ellipsis", max_width=64)

        for package in packages:
            row = [
                Text(package.name, style="luna.pkg"),
                Text(package.version or "-", style="luna.version"),
            ]
            if has_extra:
                row.append(Text(package.extra or "-", style="luna.desc"))
            table.add_row(*row)

        console.print(f"[luna.brand]{mgr.name}[/] [luna.desc]已安装 {len(packages)} 个包[/]")
        console.print(table)
        info(f"使用 [luna.pkg]luna info -m {mgr.name} <包>[/] 查看包详情。")

    @add_command(app, "which", ("where",))
    def which_cmd(
        name: Annotated[str, typer.Argument(help="要查找的包名或命令名")],
        manager: Annotated[
            str | None,
            typer.Option(
                "-m",
                "--manager",
                autocompletion=complete_manager,
                help="只在指定管理器中查找（默认查找所有可用且支持列表的管理器）",
            ),
        ] = None,
        exact: Annotated[
            bool,
            typer.Option("--exact", help="只匹配完全同名的包，不进行模糊查找"),
        ] = False,
        json_output: Annotated[
            bool,
            typer.Option("--json", help="以 JSON 格式输出"),
        ] = False,
    ) -> None:
        """查找某个包或命令是由哪个管理器安装的。

        [dim]示例：[/dim]
        [luna.pkg]luna which ripgrep[/]
        [luna.pkg]luna which -m npm typescript[/]
        [luna.pkg]luna which rg --json[/]
        """
        query = name.strip()
        if not query:
            raise LunaError("请指定要查找的包名或命令名，例如：luna which ripgrep。")

        targets = _list_targets(manager)
        if not targets:
            raise LunaError("没有可用且支持列出已安装包的管理器。")

        command_path = shutil.which(query)
        query_lower = query.lower()
        exact_matches: list[tuple[str, Any]] = []
        partial_matches: list[tuple[str, Any]] = []
        failures: list[tuple[str, str]] = []
        succeeded = 0
        for mgr in targets:
            try:
                packages = mgr.list_installed()
            except Exception as exc:  # noqa: BLE001 - 某个管理器失败不影响其它管理器
                failures.append((mgr.name, str(exc)))
                continue
            succeeded += 1
            for package in packages:
                package_lower = package.name.lower()
                if package_lower == query_lower:
                    exact_matches.append((mgr.name, package))
                elif query_lower in package_lower:
                    partial_matches.append((mgr.name, package))

        if exact_matches:
            matches = exact_matches
            fuzzy = False
        elif exact:
            matches = []
            fuzzy = False
        else:
            matches = partial_matches
            fuzzy = True
        matches.sort(key=lambda item: (item[1].name.lower(), _manager_order(item[0]), item[0]))

        if json_output:
            payload = {
                "query": query,
                "exact": exact,
                "fuzzy": fuzzy and bool(matches),
                "command": command_path,
                "matches": [
                    {
                        "manager": manager_name,
                        "name": package.name,
                        "version": package.version,
                        "extra": package.extra,
                    }
                    for manager_name, package in matches
                ],
                "failures": [
                    {"manager": manager_name, "error": error}
                    for manager_name, error in failures
                ],
            }
            typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
            return

        for manager_name, error in failures:
            warn(f"{manager_name} 读取已安装包失败，已跳过：{error}")
        if succeeded == 0:
            raise LunaError("所有目标管理器都读取失败，无法查找已安装包。")

        if command_path:
            console.print(f"[luna.label]命令路径[/]  [luna.cmd]{command_path}[/]")

        if not matches:
            if command_path:
                info(f"没有找到名为 [luna.pkg]{query}[/] 的已安装包记录，它可能是手动安装或别名。")
            else:
                info(f"没有找到已安装的包 [luna.pkg]{query}[/]。")
                if partial_matches and exact:
                    info("可以去掉 --exact 尝试模糊匹配。")
                elif partial_matches:
                    info("可以试试 luna search <关键词> 搜索可用包。")
                else:
                    info("可以试试 luna search <关键词> 搜索可用包，或 luna list -m <管理器> 查看已安装包。")
            return

        header_suffix = "（模糊匹配）" if fuzzy else ""
        console.print(
            f"[luna.desc]查找[/] [luna.pkg]{query}[/]"
            f"[luna.desc]：在 {len(targets)} 个管理器中找到 {len(matches)} 个匹配{header_suffix}[/]"
        )
        has_extra = any(package.extra for _, package in matches)
        table = Table(
            box=box.SIMPLE_HEAD,
            show_header=True,
            header_style="luna.manager",
            padding=(0, 1),
            expand=False,
        )
        table.add_column("MANAGER", no_wrap=True)
        table.add_column("PACKAGE", no_wrap=True)
        table.add_column("VERSION", no_wrap=True)
        if has_extra:
            table.add_column("EXTRA", overflow="ellipsis", max_width=48)
        for manager_name, package in matches:
            cells = [
                Text(manager_name, style="luna.manager"),
                Text(package.name, style="luna.pkg"),
                Text(package.version or "-", style="luna.version"),
            ]
            if has_extra:
                cells.append(Text(package.extra or "-", style="luna.desc"))
            table.add_row(*cells)
        console.print(table)
        example_manager, example_package = matches[0]
        info(
            f"查看详情：luna info -m {example_manager} {shlex.quote(example_package.name)}"
        )

    @add_command(app, "stats", ("stat",))
    def stats_cmd(
        manager: Annotated[
            str | None,
            typer.Option(
                "-m",
                "--manager",
                autocompletion=complete_manager,
                help="只统计指定管理器（默认统计所有可用且支持列表的管理器）",
            ),
        ] = None,
        json_output: Annotated[
            bool,
            typer.Option("--json", help="以 JSON 格式输出"),
        ] = False,
    ) -> None:
        """统计各管理器的已安装包数量和缓存中的可升级数量。

        可升级数量来自最近一次 `luna outdated` / `luna outdated --all` 的缓存，
        不会在这里实时运行检查。

        [dim]示例：[/dim]
        [luna.pkg]luna stats[/]
        [luna.pkg]luna stats -m uv[/]
        [luna.pkg]luna stats --json[/]
        """
        targets = _list_targets(manager)
        if not targets:
            if json_output:
                typer.echo(
                    json.dumps(
                        {
                            "managers": [],
                            "total_installed": 0,
                            "unique_packages": 0,
                            "total_outdated": 0,
                            "cache_time": None,
                            "failures": [],
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return
            info("没有可用且支持列出已安装包的管理器。")
            return

        rules = load_config().outdated_ignore
        cached = read_outdated_cache()
        cache_time = cached[0] if cached is not None else None
        cached_managers = cached[1] if cached is not None else {}

        rows: list[dict[str, Any]] = []
        all_names: set[str] = set()
        failures: list[tuple[str, str]] = []
        for mgr in targets:
            try:
                packages = mgr.list_installed()
            except Exception as exc:  # noqa: BLE001 - 某个管理器失败不影响其它统计
                failures.append((mgr.name, str(exc)))
                continue
            names = {package.name for package in packages}
            all_names.update(names)
            outdated_count: int | None = None
            if mgr.name in cached_managers:
                outdated_count = sum(
                    1
                    for item in cached_managers[mgr.name]
                    if not is_ignored(mgr.name, item.name, rules)
                )
            rows.append(
                {
                    "manager": mgr.name,
                    "installed": len(packages),
                    "unique": len(names),
                    "outdated": outdated_count,
                }
            )

        total_installed = sum(row["installed"] for row in rows)
        total_outdated = sum(
            row["outdated"] for row in rows if row["outdated"] is not None
        )

        if json_output:
            payload = {
                "managers": rows,
                "total_installed": total_installed,
                "unique_packages": len(all_names),
                "total_outdated": total_outdated,
                "cache_time": int(cache_time) if cache_time is not None else None,
                "failures": [
                    {"manager": manager_name, "error": error}
                    for manager_name, error in failures
                ],
            }
            typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
            return

        for manager_name, error in failures:
            warn(f"{manager_name} 读取已安装包失败，已跳过：{error}")
        if not rows:
            raise LunaError("所有目标管理器都读取失败，无法统计已安装包。")

        table = Table(
            box=box.SIMPLE_HEAD,
            show_header=True,
            header_style="luna.manager",
            padding=(0, 1),
            expand=False,
        )
        table.add_column("MANAGER", no_wrap=True)
        table.add_column("INSTALLED", justify="right", no_wrap=True)
        table.add_column("OUTDATED", justify="right", no_wrap=True)
        for row in rows:
            outdated = row["outdated"]
            if outdated is None:
                outdated_cell = Text("-", style="luna.muted")
            else:
                outdated_cell = Text(
                    str(outdated), style="luna.warn" if outdated else "luna.ok"
                )
            table.add_row(
                Text(row["manager"], style="luna.manager"),
                Text(str(row["installed"]), style="luna.version"),
                outdated_cell,
            )
        console.print(
            f"[luna.brand]安装统计[/] [luna.desc]已统计 {len(rows)} 个管理器[/]"
        )
        console.print(table)
        if cache_time is None:
            info(
                f"共 {total_installed} 个已安装包（{len(all_names)} 个不同包名）；"
                "还没有可升级缓存，运行 luna outdated --all 检查更新。"
            )
        else:
            when = datetime.fromtimestamp(cache_time).strftime("%Y-%m-%d %H:%M:%S")
            info(
                f"共 {total_installed} 个已安装包（{len(all_names)} 个不同包名），"
                f"{total_outdated} 个可升级（缓存于 {when}；运行 luna outdated --all 刷新）。"
            )
        info("提示：luna which <包名> 可以查找已安装的包属于哪个管理器。")

    @add_command(app, "info", ("show",), context_settings=EXTRA_ARGS_CONTEXT)
    def info_cmd(
        ctx: typer.Context,
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", autocompletion=complete_manager, help="强制使用指定的包管理器"),
        ] = None,
        dry_run: Annotated[
            bool,
            typer.Option("--dry-run", help="只显示将要执行的命令，不实际运行"),
        ] = False,
    ) -> None:
        """查看包信息（直接展示底层包管理器的原始输出）。

        [dim]示例：[/dim]
        [luna.pkg]luna info ripgrep[/]
        [luna.pkg]luna info -m npm typescript[/]
        """
        packages, extra = split_passthrough(ctx.args)
        if not packages:
            raise LunaError("请至少指定一个要查看信息的包，例如：luna info ripgrep。")

        groups = resolve_package_groups(packages, manager)
        for name, pkgs in groups:
            mgr = ready_manager(name)
            if not mgr.supports("info"):
                supported = [m.name for m in all_managers() if m.supports("info")]
                raise LunaError(f"{mgr.name} 不支持查看包信息（支持：{', '.join(supported)}）")
            commands = mgr.info(pkgs)
            if extra:
                warn(f"{mgr.name} 的 info 命令忽略额外选项：{' '.join(extra)}")
            execute(commands, dry_run=dry_run, report=False, record=False)
