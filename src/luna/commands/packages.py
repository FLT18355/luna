"""list / info 命令。"""

from __future__ import annotations

from typing import Annotated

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
from luna.errors import LunaError
from luna.registry import all_managers, resolve_default, resolve_manager
from luna.runner import execute
from luna.theme import console, info, warn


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
