"""各 agent 的 skills 目录检测与软链接管理（支持全局与项目作用域）。"""

from __future__ import annotations

import difflib
import os
from dataclasses import dataclass
from pathlib import Path

from luna.errors import LunaError
from luna.skills.locations import (
    SkillScope,
    config_home,
    global_scope,
    home_dir,
    installed_skill_names,
)


@dataclass(frozen=True)
class AgentSpec:
    """一个支持 skills 的 agent。"""

    key: str
    label: str
    directory: Path


@dataclass
class LinkOutcome:
    """一次软链接操作的结果。"""

    agent: str
    label: str
    path: str
    status: str
    message: str = ""

    def to_dict(self) -> dict[str, str]:
        data = {
            "agent": self.agent,
            "label": self.label,
            "path": self.path,
            "status": self.status,
        }
        if self.message:
            data["message"] = self.message
        return data


def _global_agent_specs() -> dict[str, AgentSpec]:
    home = home_dir()
    claude_base = Path(
        os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude"
    ).expanduser()
    codex_base = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    opencode_base = config_home() / "opencode"

    specs = [
        AgentSpec("claude-code", "Claude Code", claude_base / "skills"),
        AgentSpec("opencode", "OpenCode", opencode_base / "skills"),
        AgentSpec("codex", "Codex", codex_base / "skills"),
        AgentSpec("cursor", "Cursor", home / ".cursor" / "skills"),
        AgentSpec("gemini-cli", "Gemini CLI", home / ".gemini" / "skills"),
        AgentSpec(
            "github-copilot", "GitHub Copilot", home / ".copilot" / "skills"
        ),
        AgentSpec("cline", "Cline", home / ".cline" / "skills"),
        AgentSpec(
            "windsurf", "Windsurf", home / ".codeium" / "windsurf" / "skills"
        ),
        AgentSpec("hermes-agent", "Hermes Agent", home / ".hermes" / "skills"),
    ]
    return {spec.key: spec for spec in specs}


def _project_agent_specs(base: Path) -> dict[str, AgentSpec]:
    """项目内的 agent skills 目录（相对于项目根目录，喵~）。"""
    specs = [
        AgentSpec("claude-code", "Claude Code", base / ".claude" / "skills"),
        AgentSpec("opencode", "OpenCode", base / ".opencode" / "skills"),
        AgentSpec("codex", "Codex", base / ".codex" / "skills"),
        AgentSpec("cursor", "Cursor", base / ".cursor" / "skills"),
        AgentSpec("gemini-cli", "Gemini CLI", base / ".gemini" / "skills"),
        AgentSpec(
            "github-copilot", "GitHub Copilot", base / ".github" / "skills"
        ),
        AgentSpec("cline", "Cline", base / ".cline" / "skills"),
        AgentSpec(
            "windsurf", "Windsurf", base / ".codeium" / "windsurf" / "skills"
        ),
        AgentSpec("hermes-agent", "Hermes Agent", base / ".hermes" / "skills"),
    ]
    return {spec.key: spec for spec in specs}


def agent_specs(scope: SkillScope | None = None) -> dict[str, AgentSpec]:
    """返回内置 agent 在指定作用域下的 skills 目录映射。"""
    target = scope or global_scope()
    if target.is_project:
        return _project_agent_specs(target.base)
    return _global_agent_specs()


ALIASES: dict[str, str] = {
    "claude": "claude-code",
    "copilot": "github-copilot",
    "gemini": "gemini-cli",
    "hermes": "hermes-agent",
    "agents": "opencode",
}


def _is_detected(spec: AgentSpec) -> bool:
    """判断 agent 在当前作用域是否已安装（检查其 skills 目录的上一级是否存在）。"""
    return spec.directory.parent.exists()


def detect_agents(scope: SkillScope | None = None) -> list[AgentSpec]:
    """返回当前作用域中检测到已安装的 agent。"""
    return [
        spec for spec in agent_specs(scope).values() if _is_detected(spec)
    ]


def parse_agent_selection(
    values: list[str] | None,
    *,
    default: str = "auto",
    scope: SkillScope | None = None,
) -> list[AgentSpec]:
    """解析 --agent 参数，支持 auto / all / none、逗号和多次传入。"""
    specs = agent_specs(scope)
    tokens: list[str] = []
    for value in values or []:
        for part in value.replace(",", " ").split():
            tokens.append(part.strip().lower())
    if not tokens:
        tokens = [default]

    selected: dict[str, AgentSpec] = {}
    for token in tokens:
        if token in {"none", "off", "no"}:
            continue
        if token in {"all", "*"}:
            for spec in specs.values():
                selected[spec.key] = spec
            continue
        if token in {"auto", "detected", "default"}:
            for spec in detect_agents(scope):
                selected[spec.key] = spec
            continue
        key = ALIASES.get(token, token)
        spec = specs.get(key)
        if spec is None:
            known = ", ".join(specs)
            matches = difflib.get_close_matches(key, list(specs), n=1, cutoff=0.5)
            hint = f"，你是不是想输入 {matches[0]}？" if matches else ""
            raise LunaError(
                f"未知的 agent：{token}{hint}（可用：auto、all、none、{known}）"
            )
        selected[spec.key] = spec
    return list(selected.values())


def _shared_skill_dir(name: str, scope: SkillScope | None = None) -> Path:
    target = scope or global_scope()
    return target.root / name


def _points_to(link: Path, target: Path) -> bool:
    """判断软链接是否指向目标（即使目标暂时不存在）。"""
    try:
        if not link.is_symlink():
            return False
        raw = os.readlink(link)
    except OSError:
        return False
    resolved = Path(raw)
    if not resolved.is_absolute():
        resolved = link.parent / resolved
    try:
        return os.path.realpath(resolved) == os.path.realpath(target)
    except OSError:
        return False


def linked_agents(name: str, scope: SkillScope | None = None) -> list[str]:
    """返回某个 skill 在当前作用域中已经链接到的 agent key 列表。"""
    target = _shared_skill_dir(name, scope)
    result: list[str] = []
    for key, spec in agent_specs(scope).items():
        if _points_to(spec.directory / name, target):
            result.append(key)
    return result


def link_skill(
    name: str,
    agents: list[AgentSpec],
    *,
    force: bool = False,
    dry_run: bool = False,
    scope: SkillScope | None = None,
) -> list[LinkOutcome]:
    """把共享目录中的 skill 链接到各 agent 目录。"""
    target = _shared_skill_dir(name, scope)
    outcomes: list[LinkOutcome] = []
    for spec in agents:
        link = spec.directory / name
        path_text = str(link)
        if link.is_symlink():
            if _points_to(link, target):
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, path_text, "unchanged")
                )
                continue
            if not force:
                outcomes.append(
                    LinkOutcome(
                        spec.key,
                        spec.label,
                        path_text,
                        "conflict",
                        "已存在指向其它位置的软链接（可用 --force 覆盖）",
                    )
                )
                continue
            if dry_run:
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, path_text, "would-link")
                )
                continue
            try:
                link.unlink()
                link.symlink_to(target)
            except OSError as exc:
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, path_text, "error", str(exc))
                )
            else:
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, path_text, "linked")
                )
            continue
        if link.exists():
            outcomes.append(
                LinkOutcome(
                    spec.key,
                    spec.label,
                    path_text,
                    "conflict",
                    "已存在同名目录或文件，未覆盖",
                )
            )
            continue
        if dry_run:
            outcomes.append(
                LinkOutcome(spec.key, spec.label, path_text, "would-link")
            )
            continue
        try:
            spec.directory.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
        except OSError as exc:
            outcomes.append(
                LinkOutcome(spec.key, spec.label, path_text, "error", str(exc))
            )
        else:
            outcomes.append(LinkOutcome(spec.key, spec.label, path_text, "linked"))
    return outcomes


def unlink_skill(
    name: str,
    agents: list[AgentSpec],
    *,
    force: bool = False,
    dry_run: bool = False,
    scope: SkillScope | None = None,
) -> list[LinkOutcome]:
    """移除各 agent 目录中指向共享 skill 的软链接，保留独立安装的目录。"""
    target = _shared_skill_dir(name, scope)
    outcomes: list[LinkOutcome] = []
    for spec in agents:
        link = spec.directory / name
        path_text = str(link)
        if link.is_symlink():
            if not _points_to(link, target) and not force:
                outcomes.append(
                    LinkOutcome(
                        spec.key,
                        spec.label,
                        path_text,
                        "skipped",
                        "软链接指向其它位置，未移除",
                    )
                )
                continue
            if dry_run:
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, path_text, "would-remove")
                )
                continue
            try:
                link.unlink()
            except OSError as exc:
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, path_text, "error", str(exc))
                )
            else:
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, path_text, "removed")
                )
            continue
        if link.exists():
            outcomes.append(
                LinkOutcome(
                    spec.key,
                    spec.label,
                    path_text,
                    "left",
                    "agent 目录中存在独立安装的同名 skill，未删除",
                )
            )
        else:
            outcomes.append(LinkOutcome(spec.key, spec.label, path_text, "absent"))
    return outcomes


def _points_into_shared(link: Path, scope: SkillScope | None = None) -> bool:
    """软链接是否指向作用域的共享 skills 目录（只清理 luna 管理的失效链接，喵~）。"""
    try:
        raw = os.readlink(link)
    except OSError:
        return False
    target = Path(raw)
    if not target.is_absolute():
        target = link.parent / target
    root_path = (scope or global_scope()).root
    try:
        resolved = Path(os.path.realpath(target))
        root = Path(os.path.realpath(root_path))
    except OSError:
        return False
    return resolved.parent == root


def sync_links(
    agents: list[AgentSpec],
    *,
    prune: bool = True,
    force: bool = False,
    dry_run: bool = False,
    scope: SkillScope | None = None,
) -> list[LinkOutcome]:
    """为所有已安装 skill 补齐链接，并清理指向共享目录的失效软链接。"""
    outcomes: list[LinkOutcome] = []
    names = installed_skill_names(scope)
    for name in names:
        outcomes.extend(
            link_skill(name, agents, force=force, dry_run=dry_run, scope=scope)
        )
    if not prune:
        return outcomes
    for spec in agents:
        if not spec.directory.is_dir():
            continue
        try:
            children = list(spec.directory.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_symlink() or child.exists():
                continue
            if not _points_into_shared(child, scope):
                continue
            if dry_run:
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, str(child), "would-prune")
                )
                continue
            try:
                child.unlink()
            except OSError as exc:
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, str(child), "error", str(exc))
                )
            else:
                outcomes.append(
                    LinkOutcome(spec.key, spec.label, str(child), "pruned")
                )
    return outcomes


def broken_links(scope: SkillScope | None = None) -> list[LinkOutcome]:
    """返回当前作用域 agent 目录中失效的软链接（只读检查）。"""
    outcomes: list[LinkOutcome] = []
    for key, spec in agent_specs(scope).items():
        if not spec.directory.is_dir():
            continue
        try:
            children = list(spec.directory.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_symlink() and not child.exists():
                outcomes.append(
                    LinkOutcome(key, spec.label, str(child), "broken")
                )
    return outcomes
