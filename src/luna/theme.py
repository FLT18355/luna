"""终端输出样式（Catppuccin Mocha 紫色系）。"""

from __future__ import annotations

from rich.console import Console
from rich.theme import Theme

LUNA_THEME = Theme(
    {
        "luna.brand": "bold #cba6f7",
        "luna.accent": "#b4befe",
        "luna.pink": "#f5c2e7",
        "luna.ok": "#a6e3a1",
        "luna.warn": "#f9e2af",
        "luna.err": "#f38ba8",
        "luna.info": "#89b4fa",
        "luna.muted": "#6c7086",
        "luna.manager": "bold #cba6f7",
        "luna.pkg": "#f5c2e7",
        "luna.version": "#94e2d5",
        "luna.desc": "#9399b2",
        "luna.cmd": "#b4befe",
        "luna.label": "bold #cba6f7",
    }
)

console = Console(theme=LUNA_THEME, highlight=False)
err_console = Console(theme=LUNA_THEME, stderr=True, highlight=False)


def success(message: str) -> None:
    console.print(f"[luna.ok]✓[/] {message}")


def info(message: str) -> None:
    console.print(f"[luna.info]·[/] {message}")


def warn(message: str) -> None:
    err_console.print(f"[luna.warn]![/] {message}")


def error(message: str) -> None:
    err_console.print(f"[luna.err]✗[/] {message}")
