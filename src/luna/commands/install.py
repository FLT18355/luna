"""install / uninstall 命令。"""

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
    warn_ignored_install_flags,
)
from luna.errors import LunaError
from luna.models import InstallOptions
from luna.runner import execute
from luna.theme import warn


def register(app: typer.Typer) -> None:
    @add_command(app, "install", ("i", "add"), context_settings=EXTRA_ARGS_CONTEXT)
    def install_cmd(
        ctx: typer.Context,
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", autocompletion=complete_manager, help="强制使用指定的包管理器"),
        ] = None,
        global_: Annotated[
            bool,
            typer.Option("-g", "--global", help="全局安装（uv / mise / bun / npm / pnpm / yarn）"),
        ] = False,
        dev: Annotated[
            bool,
            typer.Option("-D", "--dev", help="作为开发依赖安装（bun / npm / pnpm / yarn）"),
        ] = False,
        trust: Annotated[
            bool,
            typer.Option("--trust", help="信任安装脚本（bun 专用）"),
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
        """安装一个或多个包。

        包名可以带 [b]管理器:[/b] 前缀来指定包管理器，例如 [luna.pkg]bun:@scope/pkg@1.2.3[/]；
        不带前缀时使用默认管理器（[luna.pkg]luna use[/] 可切换）。

        [dim]示例：[/dim]
        [luna.pkg]luna install ripgrep[/] — 使用默认管理器安装
        [luna.pkg]luna i bun:@scope/pkg@1.0.0 -g --trust[/] — 用 bun 全局安装并信任脚本
        [luna.pkg]luna i 'mise:github:BurntSushi/ripgrep@latest' -g[/] — 用 mise 全局安装
        [luna.pkg]luna i uv:ruff -g[/] — 用 uv 安装命令行工具
        [luna.pkg]luna i -m npm typescript -g[/] — 强制使用 npm

        mise 的标识符可能包含冒号或括号（如 mise:git(xxx):xxx），第一个冒号前是管理器名，
        后面的内容会原样传给 mise；包含括号时请用引号包住整段参数。
        未知的选项会原样透传给底层包管理器；带值的透传选项请用 --opt=value 形式。
        """
        if global_ and dev:
            raise LunaError("--global 和 --dev 不能同时使用。")

        packages, extra = split_passthrough(ctx.args)
        if not packages:
            raise LunaError("请至少指定一个要安装的包，例如：luna i ripgrep 或 luna i uv:ruff -g。")
        groups = resolve_package_groups(packages, manager)
        yes = auto_confirm(yes)

        pending = []
        for name, pkgs in groups:
            mgr = ready_manager(name)
            opts = InstallOptions(global_=global_, dev=dev, trust=trust, yes=yes, extra=extra)
            warn_ignored_install_flags(mgr, opts)
            pending.extend(mgr.install(pkgs, opts))
        execute(pending, dry_run=dry_run, ask=not yes)

    @add_command(app, "uninstall", ("remove", "rm"), context_settings=EXTRA_ARGS_CONTEXT)
    def uninstall_cmd(
        ctx: typer.Context,
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", autocompletion=complete_manager, help="强制使用指定的包管理器"),
        ] = None,
        global_: Annotated[
            bool,
            typer.Option("-g", "--global", help="卸载全局安装的包（bun / npm / pnpm / yarn）"),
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
        """卸载一个或多个包。

        [dim]示例：[/dim]
        [luna.pkg]luna uninstall ripgrep[/] — 卸载默认管理器中的包
        [luna.pkg]luna rm -g bun:@scope/pkg[/] — 卸载 bun 全局包
        """
        packages, extra = split_passthrough(ctx.args)
        if not packages:
            raise LunaError("请至少指定一个要卸载的包，例如：luna rm ripgrep 或 luna rm -g uv:ruff。")

        groups = resolve_package_groups(packages, manager)
        yes = auto_confirm(yes)
        pending = []
        for name, pkgs in groups:
            mgr = ready_manager(name)
            opts = InstallOptions(global_=global_, yes=yes, extra=extra)
            if global_ and not mgr.supports_global:
                warn(f"{mgr.name} 不支持全局安装选项，已忽略 --global。")
            pending.extend(mgr.uninstall(pkgs, opts))
        execute(pending, dry_run=dry_run, ask=not yes)
