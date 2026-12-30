"""不带子命令运行 luna 时的欢迎页（轻量实现，不依赖 Typer / Rich）。"""

from __future__ import annotations

import os
import shlex
import shutil
import sys
import unicodedata
from pathlib import Path

from luna import __version__
from luna.catalog import MANAGER_EXECUTABLES
from luna.config import Config, load_config
from luna.errors import LunaError
from luna.history import last_entry
from luna.probe import available_map, default_manager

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

BANNER_COLORS = ("purple", "lavender", "mauve", "pink", "purple", "lavender", "pink")

QUICK_COMMANDS: tuple[tuple[str, str], ...] = (
    ("luna i <包>", "使用默认管理器安装"),
    ("luna i bun:<包> -g", "指定管理器并全局安装"),
    ("luna i uv:ruff -g", "用 uv 安装命令行工具"),
    ("luna s <关键词>", "搜索软件包"),
    ("luna up", "升级已安装的包"),
    ("luna outdated", "检查可升级的包"),
    ("luna use <管理器>", "纳入并设为默认"),
    ("luna managers [管理器]", "查看管理器列表或详情"),
    ("luna history", "查看最近的操作记录"),
)

PROJECT_HINTS: tuple[tuple[str, str], ...] = (
    ("pyproject.toml", "检测到 pyproject.toml，可用 luna i uv:<工具> -g 安装 Python 工具"),
    ("package.json", "检测到 package.json，可用 luna i bun:<包> -g 全局安装"),
    (".mise.toml", "检测到 .mise.toml，可用 luna i mise:<工具> 安装开发工具"),
    ("Cargo.toml", "检测到 Cargo.toml，可用 luna i cargo:<工具> 安装 Rust 工具"),
)


def _color_enabled() -> bool:
    if os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    force = os.environ.get("FORCE_COLOR")
    if force is not None and force != "0":
        return True
    return sys.stdout.isatty()


def _paint(text: str, color: str, *, bold: bool = False, enabled: bool = True) -> str:
    if not enabled:
        return text
    hex_color = PALETTE[color]
    red, green, blue = (int(hex_color[i : i + 2], 16) for i in (0, 2, 4))
    prefix = f"\x1b[1;38;2;{red};{green};{blue}m" if bold else f"\x1b[38;2;{red};{green};{blue}m"
    return f"{prefix}{text}\x1b[0m"


def _display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def load_banner() -> str:
    path = Path(__file__).resolve().parent / "assets" / "banner.txt"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = "luna"
    lines = [line.rstrip() for line in text.strip("\n").splitlines()]
    return "\n".join(lines) or "luna"


def _project_hint() -> str | None:
    """根据当前目录里的项目文件给出一行与场景相关的提示。"""
    try:
        cwd = Path.cwd()
    except OSError:
        return None
    for filename, hint in PROJECT_HINTS:
        try:
            if (cwd / filename).exists():
                return hint
        except OSError:
            continue
    return None


def render_welcome() -> None:
    """只输入 luna 时展示的简化欢迎页，所有内容统一左对齐。"""
    color = _color_enabled()
    columns = shutil.get_terminal_size((100, 24)).columns
    out: list[str] = [""]

    def line(text: str = "") -> None:
        out.append(text)

    # 艺术字：与其余内容保持相同的 2 格左边距
    if columns < 46:
        line("  " + _paint("luna", "purple", bold=True, enabled=color))
    else:
        for index, banner_line in enumerate(load_banner().splitlines()):
            banner_color = BANNER_COLORS[index % len(BANNER_COLORS)]
            line("  " + _paint(banner_line, banner_color, bold=True, enabled=color))

    tagline = (
        _paint("统一多个包管理器的命令行工具", "subtext", enabled=color)
        + _paint("  ·  ", "muted", enabled=color)
        + _paint(f"v{__version__}", "pink", enabled=color)
    )
    line("  " + tagline)
    line()

    config_warning: str | None = None
    try:
        config = load_config()
    except LunaError as exc:
        config = Config()
        config_warning = str(exc)

    available = available_map()
    default_name, default_source = default_manager(config, available=available)
    available_count = sum(1 for path in available.values() if path)
    recent = last_entry()
    project_hint = _project_hint()

    labels = ["默认管理器", "已纳入", "管理器"]
    if recent is not None:
        labels.append("最近操作")
    if project_hint:
        labels.append("当前项目")
    label_width = max(_display_width(label) for label in labels)

    def status_row(label: str, value: str) -> None:
        line("  " + _paint(_pad(label, label_width), "purple", bold=True, enabled=color) + "  " + value)

    if default_name:
        default_value = _paint(default_name, "purple", bold=True, enabled=color)
        default_value += _paint(f"（{default_source}）", "subtext", enabled=color)
    else:
        default_value = _paint(default_source or "未检测到可用的包管理器", "yellow", enabled=color)
    status_row("默认管理器", default_value)

    if config.enabled:
        enabled_value = _paint(", ".join(config.enabled), "lavender", enabled=color)
    else:
        enabled_value = _paint("（无，可使用 luna use 添加）", "subtext", enabled=color)
    status_row("已纳入", enabled_value)
    status_row(
        "管理器",
        _paint(
            f"{available_count} / {len(MANAGER_EXECUTABLES)} 个内置管理器可用",
            "subtext",
            enabled=color,
        ),
    )

    if recent is not None:
        command = shlex.join(recent.argv)
        if len(command) > 64:
            command = command[:61] + "..."
        recent_value = (
            _paint(recent.when, "subtext", enabled=color)
            + _paint("  ", "muted", enabled=color)
            + _paint(command, "teal", enabled=color)
        )
        status_row("最近操作", recent_value)

    if project_hint:
        status_row("当前项目", _paint(project_hint, "subtext", enabled=color))

    line()
    line("  " + _paint("常用命令", "purple", bold=True, enabled=color))
    command_width = max(_display_width(command) for command, _ in QUICK_COMMANDS)
    show_description = columns >= 72
    for command, description in QUICK_COMMANDS:
        if show_description:
            row = (
                "    "
                + _paint(_pad(command, command_width), "lavender", enabled=color)
                + "  "
                + _paint(description, "subtext", enabled=color)
            )
        else:
            row = "    " + _paint(command, "lavender", enabled=color)
        line(row)

    line()
    if config_warning:
        hint = _paint(f"配置文件读取失败：{config_warning}", "red", enabled=color)
    elif default_name is None:
        hint = "没有检测到可用的包管理器，运行 luna doctor 检查环境。"
    elif not config.enabled:
        hint = "运行 luna use <管理器> 可以把常用管理器纳入 luna。"
    else:
        hint = "运行 luna outdated 检查更新，luna daemon start 可开启后台缓存刷新。"
    line("  " + _paint("提示", "yellow", bold=True, enabled=color) + "  " + hint)

    footer = (
        _paint("luna --help", "lavender", enabled=color)
        + _paint(" 查看全部命令  ·  ", "muted", enabled=color)
        + _paint("luna config", "lavender", enabled=color)
        + _paint(" 修改配置  ·  ", "muted", enabled=color)
        + _paint("luna doctor", "lavender", enabled=color)
        + _paint(" 检查环境", "muted", enabled=color)
    )
    line("  " + footer)
    line()

    sys.stdout.write("\n".join(out) + "\n")
