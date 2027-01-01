"""update / upgrade 命令。"""

from __future__ import annotations

from typing import Annotated

import typer

from luna.commands._helpers import (
    EXTRA_ARGS_CONTEXT,
    add_command,
    auto_confirm,
    complete_manager,
    ready_manager,
    resolve_package_groups,
    split_passthrough,
)
from luna.errors import LunaError
from luna.models import InstallOptions
from luna.registry import all_managers, resolve_default, resolve_manager
from luna.runner import execute
from luna.theme import warn


def register(app: typer.Typer) -> None:
    @add_command(app, "update", ("refresh",))
    def update_cmd(
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", autocompletion=complete_manager, help="指定包管理器（默认使用当前默认管理器）"),
        ] = None,
        yes: Annotated[
            bool,
            typer.Option("-y", "--yes", help="自动确认，不进行交互询问"),
        ] = False,
        dry_run: Annotated[
            bool,
            typer.Option("--dry-run", help="只显示将要执行的命令，不实际运行"),
        ] = False,
    ) -> None:
        """刷新包管理器的索引 / 元数据。

        例如默认管理器是 pacman 时，[luna.pkg]luna update[/] 等价于 [luna.pkg]sudo pacman -Sy[/]。
        支持刷新索引的管理器：pacman、paru、yay、apt、dnf、brew、flatpak。
        """
        name = resolve_manager(manager).name if manager else resolve_default()
        mgr = ready_manager(name)
        if not mgr.supports("update"):
            supported = [m.name for m in all_managers() if m.supports("update")]
            raise LunaError(f"{mgr.name} 不支持刷新索引（支持：{', '.join(supported)}）")
        yes = auto_confirm(yes)
        execute(mgr.update(), dry_run=dry_run, ask=not yes)

    @add_command(app, "upgrade", ("up",), context_settings=EXTRA_ARGS_CONTEXT)
    def upgrade_cmd(
        ctx: typer.Context,
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", autocompletion=complete_manager, help="强制使用指定的包管理器"),
        ] = None,
        global_: Annotated[
            bool,
            typer.Option("-g", "--global", help="升级全局安装的包（uv / mise / bun / npm / pnpm / yarn）"),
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
        """升级已安装的包。不带包名时升级全部。

        默认管理器是 pacman 时，[luna.pkg]luna upgrade[/] 等价于 [luna.pkg]sudo pacman -Syu[/]。
        也可以带包名或 管理器: 前缀来只升级指定的包。

        [dim]示例：[/dim]
        [luna.pkg]luna upgrade[/] — 升级全部（pacman 下等价于 sudo pacman -Syu）
        [luna.pkg]luna up -y[/] — 自动确认全部升级
        [luna.pkg]luna up -m bun -g[/] — 升级 bun 全局包
        [luna.pkg]luna up ripgrep[/] — 只升级 ripgrep
        """
        packages, extra = split_passthrough(ctx.args)
        if packages:
            groups = resolve_package_groups(packages, manager)
        else:
            name = resolve_manager(manager).name if manager else resolve_default()
            groups = [(name, [])]

        yes = auto_confirm(yes)
        pending = []
        for name, pkgs in groups:
            mgr = ready_manager(name)
            opts = InstallOptions(global_=global_, yes=yes, extra=extra)
            if global_ and not mgr.supports_global:
                warn(f"{mgr.name} 不支持全局安装选项，已忽略 --global。")
            pending.extend(mgr.upgrade(pkgs, opts))
        execute(pending, dry_run=dry_run, ask=not yes)
