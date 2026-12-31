"""doctor 命令。"""

from __future__ import annotations

import platform
import sys

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna import __version__
from luna.cache import cache_stats, human_size
from luna.commands._helpers import add_command
from luna.commands.use import render_managers_table
from luna.config import Config, config_path, load_config
from luna.daemon import status as daemon_status
from luna.errors import LunaError
from luna.history import history_path
from luna.paths import cache_dir
from luna.probe import available_map
from luna.registry import resolve_default
from luna.runner import is_root, privilege_tool
from luna.skills.agents import broken_links, detect_agents
from luna.skills.locations import (
    count_installed_skills,
    lock_path,
    project_scope,
    skills_root,
)
from luna.skills.lock import load_lock
from luna.theme import console, info, success


def register(app: typer.Typer) -> None:
    @add_command(app, "doctor", ())
    def doctor_cmd() -> None:
        """检查运行环境、配置和包管理器可用性。"""
        config_error: str | None = None
        try:
            config = load_config()
        except LunaError as exc:
            config = Config()
            config_error = str(exc)
        profile = config_path()
        issues: list[str] = []
        if config_error is not None:
            issues.append(f"配置文件读取失败：{config_error}")

        table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
        table.add_column(style="luna.label", no_wrap=True)
        table.add_column()

        table.add_row("luna 版本", Text(__version__, style="luna.version"))
        table.add_row("Python", Text(sys.version.split()[0], style="luna.version"))
        table.add_row("系统", Text(platform.platform(), style="luna.desc"))

        path_text = Text(str(profile), style="luna.accent")
        path_text.append("（已创建）" if profile.exists() else "（尚未创建）", style="luna.desc")
        table.add_row("配置文件", path_text)
        if not profile.exists():
            issues.append("尚未创建配置文件，运行 luna use <管理器> 或 luna config set 会自动创建。")

        count, total = cache_stats()
        table.add_row("缓存目录", Text(f"{cache_dir()}（{count} 个文件，{human_size(total)}）", style="luna.accent"))

        if config_error is None:
            try:
                default_name = resolve_default()
                default_text = Text(default_name, style="luna.brand")
                default_text.append("（来自配置）" if config.default else "（自动探测）", style="luna.desc")
            except LunaError as exc:
                default_text = Text("不可用", style="luna.err")
                issues.append(str(exc))
        else:
            default_text = Text("未知（配置读取失败）", style="luna.err")
        table.add_row("默认管理器", default_text)

        enabled_text = (
            Text(", ".join(config.enabled), style="luna.accent")
            if config.enabled
            else Text("（无）", style="luna.desc")
        )
        table.add_row("已纳入管理器", enabled_text)
        if not config.enabled and config_error is None:
            issues.append("还没有纳入任何管理器，运行 luna use <管理器> 可以固定默认管理器。")

        history_text = Text(str(history_path()), style="luna.accent")
        history_text.append("（记录开启）" if config.history_enabled else "（记录关闭）", style="luna.desc")
        table.add_row("操作历史", history_text)
        if not config.history_enabled:
            issues.append("操作历史记录已关闭，可用 luna config set history_enabled true 开启。")

        skills_dir = skills_root()
        skills_count = count_installed_skills()
        skills_text = Text(str(skills_dir), style="luna.accent")
        if skills_dir.is_dir():
            skills_text.append(f"（{skills_count} 个 skills）", style="luna.desc")
        else:
            skills_text.append("（尚未创建）", style="luna.desc")
        table.add_row("全局 Skills", skills_text)

        lock_file = lock_path()
        lock_text = Text(str(lock_file), style="luna.accent")
        try:
            lock_data = load_lock()
        except LunaError as exc:
            lock_text.append("（读取失败）", style="luna.err")
            issues.append(f"skills 锁文件读取失败：{exc}")
        else:
            if lock_file.exists():
                lock_text.append(f"（记录 {len(lock_data.skills)} 个）", style="luna.desc")
            else:
                lock_text.append("（尚未创建）", style="luna.desc")
        table.add_row("Skills 锁文件", lock_text)

        skill_agents = detect_agents()
        broken = broken_links()
        if skill_agents:
            agents_text = Text("、".join(spec.key for spec in skill_agents), style="luna.accent")
        else:
            agents_text = Text("（未检测到）", style="luna.desc")
        if broken:
            agents_text.append(f"（{len(broken)} 个失效链接）", style="luna.warn")
            issues.append(
                f"发现 {len(broken)} 个失效的 skills 软链接，可运行 luna skills sync 清理。"
            )
        table.add_row("Skills Agent", agents_text)

        project = project_scope()
        if project.root.is_dir() or project.lock_file.exists():
            project_count = count_installed_skills(project)
            project_text = Text(str(project.root), style="luna.accent")
            project_text.append(f"（{project_count} 个项目 skills）", style="luna.desc")
            if project.lock_file.exists():
                project_text.append(f"，锁文件 {project.lock_file.name}", style="luna.desc")
            table.add_row("项目 Skills", project_text)
            project_broken = broken_links(project)
            if project_broken:
                issues.append(
                    f"当前项目发现 {len(project_broken)} 个失效的 skills 软链接，"
                    "可运行 luna skills sync --project 清理。"
                )

        daemon = daemon_status()
        if daemon.running:
            daemon_text = Text("运行中", style="luna.ok")
            if daemon.pid is not None:
                daemon_text.append(f"（PID {daemon.pid}）", style="luna.desc")
        else:
            daemon_text = Text("未运行（可选）", style="luna.desc")
        table.add_row("后台守护", daemon_text)

        if is_root():
            privileges = "root"
        else:
            tool = privilege_tool()
            privileges = tool or "无（需要 root 的操作可能失败）"
            if tool is None:
                issues.append("没有找到 sudo 或 doas，需要 root 权限的操作可能失败。")
        table.add_row("提权工具", Text(privileges, style="luna.desc"))

        if not any(available_map().values()):
            issues.append("没有检测到任何可用的包管理器，请先安装一个。")

        console.print("[luna.brand]环境检查[/]")
        console.print(table)
        if config_error is None:
            console.print()
            render_managers_table()

        console.print()
        if issues:
            console.print("[luna.brand]建议[/]")
            for issue in issues:
                console.print(f"[luna.warn]![/] {issue}")
        else:
            success("环境检查通过，没有发现明显问题。")
        if not daemon.running:
            info("提示：luna daemon start 可启用后台缓存刷新（可选），让版本和更新检查更快。")
        if skills_count == 0:
            info("提示：luna skills add owner/repo 可安装全局 skills（默认目录 ~/.agents/skills/）。")
