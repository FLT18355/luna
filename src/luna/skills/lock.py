"""读写 skills 锁文件。

全局锁文件兼容 skills CLI（npx skills）的 v3 `.skill-lock.json`；
项目锁文件使用项目根目录的 `skills-lock.json`，兼容其 v2 格式。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from luna.errors import LunaError
from luna.skills.locations import SkillScope, global_scope

GLOBAL_VERSION = 3
PROJECT_VERSION = 2
CURRENT_VERSION = GLOBAL_VERSION


def now_iso() -> str:
    """返回与 skills CLI 相同格式的 UTC 时间戳。"""
    return (
        datetime.now(UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


@dataclass
class LockEntry:
    """单个 skill 的来源与更新信息。"""

    source: str = ""
    source_type: str = ""
    source_url: str = ""
    skill_path: str = ""
    skill_folder_hash: str = ""
    commit: str = ""
    installed_at: str = ""
    updated_at: str = ""
    plugin_name: str = ""
    ref: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LockEntry:
        known = {
            "source",
            "sourceType",
            "sourceUrl",
            "skillPath",
            "skillFolderHash",
            "computedHash",
            "commit",
            "installedAt",
            "updatedAt",
            "pluginName",
            "ref",
        }
        extra = {key: value for key, value in data.items() if key not in known}

        def text(key: str) -> str:
            value = data.get(key)
            return value if isinstance(value, str) else ""

        # 全局锁用 skillFolderHash，项目锁（npx skills v2）用 computedHash 喵~
        folder_hash = text("skillFolderHash") or text("computedHash")
        return cls(
            source=text("source"),
            source_type=text("sourceType"),
            source_url=text("sourceUrl"),
            skill_path=text("skillPath"),
            skill_folder_hash=folder_hash,
            commit=text("commit"),
            installed_at=text("installedAt"),
            updated_at=text("updatedAt"),
            plugin_name=text("pluginName"),
            ref=text("ref"),
            extra=extra,
        )

    def to_dict(self, *, project: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = dict(self.extra)
        if self.source:
            data["source"] = self.source
        if self.source_type:
            data["sourceType"] = self.source_type
        if self.source_url:
            data["sourceUrl"] = self.source_url
        if self.skill_path:
            data["skillPath"] = self.skill_path
        if self.skill_folder_hash:
            data["computedHash" if project else "skillFolderHash"] = (
                self.skill_folder_hash
            )
        if self.commit:
            data["commit"] = self.commit
        if self.installed_at:
            data["installedAt"] = self.installed_at
        if self.updated_at:
            data["updatedAt"] = self.updated_at
        if self.plugin_name:
            data["pluginName"] = self.plugin_name
        if self.ref:
            data["ref"] = self.ref
        return data


@dataclass
class SkillLock:
    """锁文件的内存表示，保留未知的顶层字段。"""

    path: Path
    version: int = GLOBAL_VERSION
    skills: dict[str, LockEntry] = field(default_factory=dict)
    dismissed: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
    project: bool = False

    def get(self, name: str) -> LockEntry | None:
        return self.skills.get(name)

    def set(self, name: str, entry: LockEntry) -> None:
        self.skills[name] = entry

    def remove(self, name: str) -> bool:
        if name not in self.skills:
            return False
        del self.skills[name]
        return True

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = dict(self.extra)
        data["version"] = PROJECT_VERSION if self.project else max(
            self.version, GLOBAL_VERSION
        )
        data["skills"] = {
            name: entry.to_dict(project=self.project)
            for name, entry in sorted(self.skills.items())
        }
        if self.project:
            # 项目锁保持 npx skills 的简洁结构，只在原本存在时保留 dismissed
            if self.dismissed:
                data["dismissed"] = self.dismissed
        else:
            data["dismissed"] = self.dismissed
        return data


def load_lock(
    path: Path | None = None,
    *,
    scope: SkillScope | None = None,
) -> SkillLock:
    """读取 lock 文件；不存在时返回空 lock，格式错误时抛出 LunaError。"""
    if scope is not None:
        target = path or scope.lock_file
        project = scope.is_project
    else:
        target = path or global_scope().lock_file
        project = False
    default_version = PROJECT_VERSION if project else GLOBAL_VERSION
    if not target.exists():
        return SkillLock(path=target, version=default_version, project=project)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise LunaError(f"无法读取 skills 锁文件 {target}：{exc}") from exc
    except json.JSONDecodeError as exc:
        raise LunaError(f"skills 锁文件格式有误 {target}：{exc}") from exc
    if not isinstance(raw, dict):
        raise LunaError(f"skills 锁文件格式有误 {target}：顶层必须是对象")

    raw_skills = raw.get("skills")
    skills: dict[str, LockEntry] = {}
    if isinstance(raw_skills, dict):
        for name, payload in raw_skills.items():
            if isinstance(name, str) and isinstance(payload, dict):
                skills[name] = LockEntry.from_dict(payload)

    raw_dismissed = raw.get("dismissed")
    dismissed = raw_dismissed if isinstance(raw_dismissed, dict) else {}

    raw_version = raw.get("version")
    if isinstance(raw_version, int) and raw_version > 0:
        version = raw_version
    else:
        version = default_version
    if not project and version < GLOBAL_VERSION:
        version = GLOBAL_VERSION

    extra = {
        key: value
        for key, value in raw.items()
        if key not in {"version", "skills", "dismissed"}
    }
    return SkillLock(
        path=target,
        version=version,
        skills=skills,
        dismissed=dismissed,
        extra=extra,
        project=project,
    )


def save_lock(lock: SkillLock) -> Path:
    """原子写入 lock 文件。"""
    path = lock.path
    payload = lock.to_dict()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
    except OSError as exc:
        raise LunaError(f"无法写入 skills 锁文件 {path}：{exc}") from exc
    return path
