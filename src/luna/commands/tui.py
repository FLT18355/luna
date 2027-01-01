"""TUI 命令。"""

from __future__ import annotations

import sys
from typing import Annotated

import typer

from luna.commands._helpers import add_command, complete_manager
from luna.errors import LunaError
from luna.theme import console


def register(app: typer.Typer) -> None:
    @add_command(app, "tui", ("ui",))
    def tui_cmd(
        manager: Annotated[
            str | None,
            typer.Option("-m", "--manager", autocompletion=complete_manager, help="启动时选中的包管理器"),
        ] = None,
    ) -> None:
        """打开交互式包管理器控制台（Textual TUI）。

        [dim]示例：[/dim]
        [luna.pkg]luna tui[/] — 打开控制台
        [luna.pkg]luna tui -m npm[/] — 以 npm 作为初始管理器打开
        """
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise LunaError("luna tui 需要在交互式终端中运行。")
        try:
            from luna.tui import run_tui

            run_tui(manager=manager)
        except LunaError as exc:
            console.print(f"[luna.err]✗[/] {exc}")
            raise typer.Exit(1) from None