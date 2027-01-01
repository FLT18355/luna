"""不带子命令运行 luna 时的欢迎页（轻量实现，不依赖 Typer / Rich）。"""

from __future__ import annotations

import os
import shlex
import sys
import unicodedata
from pathlib import Path

from luna import __version__
from luna.catalog import MANAGER_EXECUTABLES
from luna.config import Config, load_config
from luna.errors import LunaError
from luna.history import last_entry
from luna.probe import available_map, default_manager
from luna.skills.locations import count_installed_skills, project_scope
from luna.term import color_enabled, paint
from luna.uv_project import UvProject, detect_uv_project

BANNER_COLORS = ("purple", "lavender", "mauve", "pink", "purple", "lavender", "pink")

QUICK_COMMANDS: tuple[tuple[str, str], ...] = (
    ("luna i <包>", "使用默认管理器安装"),
    ("luna s <关键词>", "搜索软件包"),
    ("luna up", "升级已安装的包"),
    ("luna tui", "打开交互式包管理器控制台"),
    ("luna project", "管理当前 uv 项目"),
    ("luna skills add <来源>", "安装 skills（-p 管理项目级）"),
)

PROJECT_HINTS: tuple[tuple[str, str], ...] = (
    ("pyproject.toml", "检测到 pyproject.toml，可用 luna i uv:<工具> -g 安装 Python 工具"),
    ("package.json", "检测到 package.json，可用 luna i bun:<包> -g 全局安装"),
    (".mise.toml", "检测到 .mise.toml，可用 luna i mise:<工具> 安装开发工具"),
    ("Cargo.toml", "检测到 Cargo.toml，可用 luna i cargo:<工具> 安装 Rust 工具"),
)


def _terminal_columns() -> int:
    """读取终端宽度；优先使用 COLUMNS 环境变量，避免导入 shutil。"""
    env_columns = os.environ.get("COLUMNS")
    if env_columns:
        try:
            value = int(env_columns)
            if value > 0:
                return value
        except ValueError:
            pass
    try:
        return os.get_terminal_size(sys.stdout.fileno()).columns
    except (OSError, ValueError):
        return 100


_paint = paint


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


def _uv_project_summary(project: UvProject) -> str:
    """欢迎页里一行紧凑的 uv 项目摘要（喵~）。"""
    parts: list[str] = [project.name]
    if project.version:
        parts.append(f"v{project.version}")
    if project.requires_python:
        parts.append(f"Python {project.requires_python}")
    elif project.python_version:
        parts.append(f"Python {project.python_version}")
    parts.append(f"{len(project.dependencies)} 个依赖")
    parts.append("已锁定" if project.has_lock else "未锁定")
    return " · ".join(parts)


def _project_hint() -> str | None:
    """根据当前目录给出一条（尽量短的）项目提示。"""
    try:
        cwd = Path.cwd()
    except OSError:
        return None
    uv_project = detect_uv_project(cwd)
    if uv_project is not None:
        return _uv_project_summary(uv_project)
    for filename, hint in PROJECT_HINTS:
        try:
            if (cwd / filename).exists():
                return hint
        except OSError:
            continue
    return None


def render_welcome() -> None:
    """只输入 luna 时展示的紧凑欢迎页，所有内容统一左对齐。"""
    color = color_enabled()
    columns = _terminal_columns()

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
    skills_total = count_installed_skills()
    project_skills = count_installed_skills(project_scope())

    labels = ["默认管理器", "已纳入", "Skills"]
    if project_hint:
        labels.append("当前项目")
    if recent is not None:
        labels.append("最近操作")
    label_width = max(_display_width(label) for label in labels)

    def status_row(label: str, value: str) -> None:
        line(
            "  "
            + _paint(_pad(label, label_width), "purple", bold=True, enabled=color)
            + "  "
            + value
        )

    # 默认管理器与管理器可用数合并成一行，喵~
    if default_name:
        default_value = _paint(default_name, "purple", bold=True, enabled=color)
        default_value += _paint(f"（{default_source}）", "subtext", enabled=color)
    else:
        default_value = _paint(
            default_source or "未检测到可用的包管理器", "yellow", enabled=color
        )
    default_value += _paint("  ·  ", "muted", enabled=color)
    default_value += _paint(
        f"{available_count}/{len(MANAGER_EXECUTABLES)} 个管理器可用",
        "subtext",
        enabled=color,
    )
    status_row("默认管理器", default_value)

    if config.enabled:
        enabled_value = _paint(", ".join(config.enabled), "lavender", enabled=color)
    else:
        enabled_value = _paint("（无，luna use 添加）", "subtext", enabled=color)
    status_row("已纳入", enabled_value)

    if skills_total or project_skills:
        skills_value = (
            _paint(f"全局 {skills_total} 个", "lavender", enabled=color)
            + _paint("  ·  ", "muted", enabled=color)
            + _paint(f"项目 {project_skills} 个", "lavender", enabled=color)
        )
    else:
        skills_value = _paint(
            "（无，luna skills add <来源> 安装）", "subtext", enabled=color
        )
    status_row("Skills", skills_value)

    if project_hint:
        status_row("当前项目", _paint(project_hint, "subtext", enabled=color))

    if recent is not None:
        command = shlex.join(recent.argv)
        if len(command) > 56:
            command = command[:53] + "..."
        recent_value = (
            _paint(recent.when, "subtext", enabled=color)
            + _paint("  ", "muted", enabled=color)
            + _paint(command, "teal", enabled=color)
        )
        status_row("最近操作", recent_value)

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

    # 只有配置异常 / 无可用管理器 / 未纳入管理器时才显示提示，避免默认页过长
    hint: str | None = None
    hint_color = "yellow"
    if config_warning:
        hint = f"配置文件读取失败：{config_warning}"
        hint_color = "red"
    elif default_name is None:
        hint = "没有检测到可用的包管理器，运行 luna doctor 检查环境。"
    elif not config.enabled:
        hint = "运行 luna use <管理器> 可以把常用管理器纳入 luna。"

    line()
    if hint:
        line(
            "  "
            + _paint("提示", "yellow", bold=True, enabled=color)
            + "  "
            + _paint(hint, hint_color, enabled=color)
        )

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
