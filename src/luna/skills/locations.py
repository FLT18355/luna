"""skills 相关目录位置。

只依赖标准库，供快速路径（luna skills path）和欢迎页直接使用。
"""

from __future__ import annotations

import os
from pathlib import Path

LOCK_FILE = ".skill-lock.json"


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
    """按优先级返回可能的 lock 文件位置。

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
    """返回实际使用的 lock 文件路径（优先复用已存在的文件）。"""
    candidates = _lock_candidates()
    for path in candidates:
        if path.exists():
            return path
    return candidates[0]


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


def installed_skill_names() -> list[str]:
    """列出共享目录中的 skill 名称（只检查目录和 SKILL.md，不解析内容）。"""
    root = skills_root()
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


def count_installed_skills() -> int:
    """快速统计全局 skills 数量，供欢迎页和 doctor 使用。"""
    return len(installed_skill_names())
