"""skills 相关目录位置与作用域（全局 / 当前项目）。

只依赖标准库，供快速路径（luna skills path）、欢迎页和项目状态直接使用。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

LOCK_FILE = ".skill-lock.json"
PROJECT_LOCK_FILE = "skills-lock.json"


def home_dir() -> Path:
    """返回用户主目录（支持 HOME 环境变量覆盖）。"""
    return Path.home()


def config_home() -> Path:
    """返回遵循 XDG 的配置根目录。"""
    value = os.environ.get("XDG_CONFIG_HOME")
    if value:
        return Path(value).expanduser()
    return home_dir() / ".config"


def skills_root() -> Path:
    """返回全局共享 skills 目录，默认 ~/.agents/skills。"""
    override = os.environ.get("LUNA_SKILLS_DIR")
    if override:
        return Path(override).expanduser()
    return home_dir() / ".agents" / "skills"


def _lock_candidates() -> list[Path]:
    """按优先级返回可能的全局 lock 文件位置。

    与 skills CLI（npx skills）保持一致：未覆盖时放在 ~/.agents/.skill-lock.json，
    如果设置了 XDG_STATE_HOME 则优先使用 $XDG_STATE_HOME/skills/.skill-lock.json。
    """
    override = os.environ.get("LUNA_SKILLS_LOCK")
    if override:
        return [Path(override).expanduser()]

    root = skills_root()
    if os.environ.get("LUNA_SKILLS_DIR"):
        return [root.parent / LOCK_FILE]

    candidates: list[Path] = []
    state_home = os.environ.get("XDG_STATE_HOME")
    if state_home:
        candidates.append(Path(state_home).expanduser() / "skills" / LOCK_FILE)
    candidates.append(root.parent / LOCK_FILE)
    # 去重同时保持顺序
    return list(dict.fromkeys(candidates))


def lock_path() -> Path:
    """返回实际使用的全局 lock 文件路径（优先复用已存在的文件）。"""
    candidates = _lock_candidates()
    for path in candidates:
        if path.exists():
            return path
    return candidates[0]


@dataclass(frozen=True)
class SkillScope:
    """skills 的管理范围：全局共享目录或当前项目目录。"""

    kind: str  # global / project
    root: Path
    lock_file: Path
    base: Path

    @property
    def is_project(self) -> bool:
        return self.kind == "project"

    @property
    def label(self) -> str:
        return "项目" if self.is_project else "全局"

    @property
    def prefix_args(self) -> list[str]:
        """命令行里用来明确指定作用域的选项（喵~）。"""
        return ["--project"] if self.is_project else []


def global_scope() -> SkillScope:
    """返回全局 skills 作用域。"""
    return SkillScope(
        kind="global",
        root=skills_root(),
        lock_file=lock_path(),
        base=home_dir(),
    )


def project_root() -> Path:
    """返回当前项目根目录（也就是命令运行时的当前目录）。"""
    return Path.cwd()


def project_skills_root(project: Path | None = None) -> Path:
    """返回项目的共享 skills 目录，默认 .agents/skills。"""
    return (project or project_root()) / ".agents" / "skills"


def project_lock_path(project: Path | None = None) -> Path:
    """返回项目的 skills 锁文件路径，兼容 npx skills 的 skills-lock.json。"""
    return (project or project_root()) / PROJECT_LOCK_FILE


def project_scope(project: Path | None = None) -> SkillScope:
    """返回当前项目的 skills 作用域。"""
    base = project or project_root()
    return SkillScope(
        kind="project",
        root=project_skills_root(base),
        lock_file=project_lock_path(base),
        base=base,
    )


def resolve_scope(*, project: bool = False, base: Path | None = None) -> SkillScope:
    """根据 --project 开关返回对应作用域。"""
    if project:
        return project_scope(base)
    return global_scope()


def find_skill_file(directory: Path) -> Path | None:
    """在 skill 目录中查找 SKILL.md（大小写不敏感）。"""
    if not directory.is_dir():
        return None
    direct = directory / "SKILL.md"
    if direct.is_file():
        return direct
    try:
        for entry in directory.iterdir():
            if entry.is_file() and entry.name.lower() == "skill.md":
                return entry
    except OSError:
        return None
    return None


def installed_skill_names(scope: SkillScope | None = None) -> list[str]:
    """列出作用域目录中的 skill 名称（只检查目录和 SKILL.md，不解析内容）。"""
    root = (scope or global_scope()).root
    if not root.is_dir():
        return []
    names: list[str] = []
    try:
        entries = list(root.iterdir())
    except OSError:
        return []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if not entry.is_dir():
            continue
        if find_skill_file(entry) is not None:
            names.append(entry.name)
    return sorted(names)


def count_installed_skills(scope: SkillScope | None = None) -> int:
    """快速统计 skills 数量，供欢迎页和 doctor 使用。"""
    return len(installed_skill_names(scope))
