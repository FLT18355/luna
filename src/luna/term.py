"""轻量的终端颜色输出，不依赖 Typer / Rich，供欢迎页和快速路径使用。"""

from __future__ import annotations

import os
import sys

PALETTE: dict[str, str] = {
    "purple": "cba6f7",
    "lavender": "b4befe",
    "mauve": "d7b8ff",
    "pink": "f5c2e7",
    "teal": "94e2d5",
    "green": "a6e3a1",
    "yellow": "f9e2af",
    "red": "f38ba8",
    "blue": "89b4fa",
    "muted": "6c7086",
    "subtext": "9399b2",
    "text": "cdd6f4",
}


def color_enabled() -> bool:
    if os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    force = os.environ.get("FORCE_COLOR")
    if force is not None and force != "0":
        return True
    try:
        return sys.stdout.isatty()
    except (OSError, ValueError):
        return False


def paint(text: str, color: str, *, bold: bool = False, enabled: bool | None = None) -> str:
    if enabled is None:
        enabled = color_enabled()
    if not enabled:
        return text
    hex_color = PALETTE[color]
    red, green, blue = (int(hex_color[i : i + 2], 16) for i in (0, 2, 4))
    prefix = f"\x1b[1;38;2;{red};{green};{blue}m" if bold else f"\x1b[38;2;{red};{green};{blue}m"
    return f"{prefix}{text}\x1b[0m"


def ok(message: str) -> None:
    sys.stdout.write(f"{paint('✓', 'green')} {message}\n")


def note(message: str) -> None:
    sys.stdout.write(f"{paint('·', 'blue')} {message}\n")


def caution(message: str) -> None:
    sys.stderr.write(f"{paint('!', 'yellow')} {message}\n")


def fail(message: str) -> None:
    sys.stderr.write(f"{paint('✗', 'red')} {message}\n")
