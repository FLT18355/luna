"""全局 skills 的安装、列表、更新、删除等高层操作。"""

from __future__ import annotations

import difflib
import fnmatch
import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from luna.errors import LunaError
from luna.skills.agents import (
    AgentSpec,
    LinkOutcome,
    agent_specs,
    link_skill,
    linked_agents,
    unlink_skill,
)
from luna.skills.frontmatter import (
    MAX_NAME_LENGTH,
    NAME_PATTERN,
    SkillFormatError,
    SkillMeta,
    read_skill_meta,
)
from luna.skills.locations import (
    SkillScope,
    global_scope,
    installed_skill_names,
    project_scope,
)
from luna.skills.lock import LockEntry, SkillLock, load_lock, now_iso, save_lock
from luna.skills.sources import (
    DiscoveredSkill,
    Source,
    SourceTree,
    discover_for_source,
    git_latest_commit,
    materialize_source,
    skill_folder_hash,
)


@dataclass
class InstalledSkill:
    """已安装在共享目录（全局或项目）中的一个 skill。"""

    name: str
    path: Path
    meta: SkillMeta | None = None
    error: str = ""
    lock: LockEntry | None = None
    linked_agents: list[str] = field(default_factory=list)
    scope: str = "global"

    @property
    def valid(self) -> bool:
        return self.meta is not None and not self.error

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "name": self.name,
            "path": str(self.path),
            "scope": self.scope,
            "valid": self.valid,
            "description": self.meta.description if self.meta else "",
            "version": self.meta.version if self.meta else "",
            "license": self.meta.license if self.meta else "",
            "linkedAgents": list(self.linked_agents),
        }
        if self.meta and self.meta.extra:
            data["extra"] = dict(self.meta.extra)
        if self.meta and self.meta.warning:
            data["warning"] = self.meta.warning
        if self.error:
            data["error"] = self.error
        if self.lock is not None:
            data["source"] = {
                "type": self.lock.source_type,
                "source": self.lock.source,
                "url": self.lock.source_url,
                "path": self.lock.skill_path,
                "commit": self.lock.commit,
                "ref": self.lock.ref,
            }
            data["installedAt"] = self.lock.installed_at
            data["updatedAt"] = self.lock.updated_at
        return data


@dataclass
class SkillActionResult:
    """一次安装 / 删除 / 更新操作的结果。"""

    name: str
    status: str
    message: str = ""
    source: str = ""
    old_commit: str = ""
    new_commit: str = ""
    old_hash: str = ""
    new_hash: str = ""
    path: str = ""
    linked: list[str] = field(default_factory=list)
    links: list[LinkOutcome] = field(default_factory=list)
    scope: str = "global"

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "name": self.name,
            "status": self.status,
            "message": self.message,
            "scope": self.scope,
            "source": self.source,
            "oldCommit": self.old_commit,
            "newCommit": self.new_commit,
            "oldHash": self.old_hash,
            "newHash": self.new_hash,
            "path": self.path,
            "linkedAgents": list(self.linked),
        }
        if self.links:
            data["links"] = [outcome.to_dict() for outcome in self.links]
        return data


def list_installed(scope: SkillScope | None = None) -> list[InstalledSkill]:
    """列出指定作用域（全局或项目）下的所有 skills（含无效项）。"""
    target = scope or global_scope()
    root = target.root
    if not root.is_dir():
        return []
    lock = load_lock(scope=target)
    result: list[InstalledSkill] = []
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise LunaError(f"无法读取 skills 目录 {root}：{exc}") from exc
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            if not entry.is_dir():
                continue
        except OSError:
            continue
        try:
            meta = read_skill_meta(entry)
            error = ""
        except SkillFormatError as exc:
            meta = None
            error = str(exc)
        result.append(
            InstalledSkill(
                name=entry.name,
                path=entry,
                meta=meta,
                error=error,
                lock=lock.get(entry.name),
                linked_agents=linked_agents(entry.name, target),
                scope=target.kind,
            )
        )
    return result


def get_installed(name: str, scope: SkillScope | None = None) -> InstalledSkill:
    """按名称读取作用域内已安装的 skill；找不到时给出相近名称建议。"""
    target = scope or global_scope()
    skills = list_installed(target)
    for skill in skills:
        if skill.name == name:
            return skill
    available = [skill.name for skill in skills]
    matches = difflib.get_close_matches(name, available, n=1, cutoff=0.5)
    hint = f"，你是不是想找 {matches[0]}？" if matches else ""
    raise LunaError(
        f"没有找到{target.label}已安装的 skill：{name}{hint}"
        f"（已安装：{', '.join(available) or '无'}）"
    )


def search_local(query: str, scope: SkillScope | None = None) -> list[InstalledSkill]:
    """按名称和描述过滤作用域内已安装的 skills。"""
    keyword = query.strip().lower()
    if not keyword:
        return []
    matches: list[InstalledSkill] = []
    for skill in list_installed(scope):
        haystack = " ".join(
            [
                skill.name,
                skill.meta.description if skill.meta else "",
                skill.meta.version if skill.meta else "",
            ]
        ).lower()
        if keyword in haystack:
            matches.append(skill)
    return matches


def _split_patterns(patterns: list[str] | None) -> list[str]:
    tokens: list[str] = []
    for value in patterns or []:
        for part in value.replace(",", " ").split():
            if part and part not in tokens:
                tokens.append(part)
    return tokens


def _matches(candidate: DiscoveredSkill, pattern: str) -> bool:
    if pattern in {"*", "all"}:
        return True
    name = candidate.meta.name if candidate.meta else candidate.directory.name
    clean = pattern.strip().strip("/")
    return (
        fnmatch.fnmatch(name, clean)
        or candidate.rel_dir == clean
        or candidate.rel_skill_path == clean
        or fnmatch.fnmatch(candidate.rel_dir, clean)
    )


def select_candidates(
    candidates: list[DiscoveredSkill],
    patterns: list[str] | None = None,
    exclude: list[str] | None = None,
) -> list[DiscoveredSkill]:
    """按 --skill / --exclude 过滤候选 skills。"""
    valid = [candidate for candidate in candidates if candidate.valid]
    if not valid:
        if candidates:
            details = "；".join(
                f"{candidate.rel_skill_path or candidate.directory.name}：{candidate.error}"
                for candidate in candidates[:3]
            )
            raise LunaError(f"来源中没有可安装的有效 skill：{details}")
        raise LunaError("来源中没有找到任何 SKILL.md。")

    tokens = _split_patterns(patterns)
    if tokens and "*" not in tokens and "all" not in tokens:
        selected: list[DiscoveredSkill] = []
        matched_tokens: set[str] = set()
        for candidate in valid:
            hits = [token for token in tokens if _matches(candidate, token)]
            if hits:
                selected.append(candidate)
                matched_tokens.update(hits)
        missing = [token for token in tokens if token not in matched_tokens]
        if missing:
            available = ", ".join(candidate.name for candidate in valid)
            raise LunaError(
                f"来源中没有匹配的 skill：{', '.join(missing)}（可用：{available}）"
            )
    else:
        selected = list(valid)

    excluded = _split_patterns(exclude)
    if excluded:
        selected = [
            candidate
            for candidate in selected
            if not any(_matches(candidate, token) for token in excluded)
        ]
        if not selected:
            raise LunaError("排除后没有剩余可安装的 skill。")

    seen: dict[str, DiscoveredSkill] = {}
    for candidate in selected:
        assert candidate.meta is not None
        name = candidate.meta.name
        if name in seen:
            raise LunaError(
                f"来源中有重复的 skill 名称：{name}（{seen[name].rel_skill_path} 与 {candidate.rel_skill_path}）"
            )
        seen[name] = candidate
    return selected


def _remove_path(path: Path) -> None:
    try:
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.exists():
            shutil.rmtree(path)
    except OSError as exc:
        raise LunaError(f"无法删除 {path}：{exc}") from exc


def _install_skill_dir(source_dir: Path, dest: Path) -> None:
    """把 skill 目录原子地复制到目标位置（覆盖旧版本，喵~）。"""
    root = dest.parent
    try:
        root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{dest.name}.tmp-", dir=root))
    except OSError as exc:
        raise LunaError(f"无法创建临时目录：{exc}") from exc
    backup: Path | None = None
    try:
        shutil.copytree(
            source_dir,
            staging,
            dirs_exist_ok=True,
            symlinks=False,
            ignore=shutil.ignore_patterns(
                ".git", ".DS_Store", "__pycache__", "node_modules", "*.pyc"
            ),
        )
        try:
            os.chmod(staging, 0o755)
        except OSError:
            pass
        if dest.is_symlink() or dest.exists():
            backup = root / f".{dest.name}.bak-{os.getpid()}-{int(time.time() * 1000)}"
            os.replace(dest, backup)
        try:
            os.replace(staging, dest)
        except OSError:
            if backup is not None and not dest.exists() and not dest.is_symlink():
                os.replace(backup, dest)
                backup = None
            raise
    except OSError as exc:
        raise LunaError(f"无法写入 skill 目录 {dest}：{exc}") from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if backup is not None and (backup.exists() or backup.is_symlink()):
            try:
                if backup.is_dir() and not backup.is_symlink():
                    shutil.rmtree(backup)
                else:
                    backup.unlink()
            except OSError:
                pass


def _build_lock_entry(
    *,
    source: Source,
    tree: SourceTree,
    candidate: DiscoveredSkill,
    existing: LockEntry | None,
) -> LockEntry:
    now = now_iso()
    same_source = existing is not None and existing.source == source.source
    return LockEntry(
        source=source.source,
        source_type=source.source_type,
        source_url=source.url,
        skill_path=candidate.rel_skill_path,
        skill_folder_hash=skill_folder_hash(tree, candidate),
        commit=tree.commit,
        installed_at=(
            existing.installed_at if same_source and existing.installed_at else now
        ),
        updated_at=now,
        plugin_name=(existing.plugin_name if same_source and existing.plugin_name else ""),
        ref=tree.ref or "",
        extra=dict(existing.extra) if existing is not None else {},
    )


def install_candidate(
    candidate: DiscoveredSkill,
    *,
    source: Source,
    tree: SourceTree,
    agents: list[AgentSpec],
    force: bool = False,
    scope: SkillScope | None = None,
) -> SkillActionResult:
    """安装（或覆盖）一个已发现的 skill，并同步 lock 与 agent 链接。"""
    target = scope or global_scope()
    if not candidate.valid or candidate.meta is None:
        return SkillActionResult(
            name=candidate.name,
            status="failed",
            message=candidate.error or "SKILL.md 无效",
            source=source.source,
            scope=target.kind,
        )

    name = candidate.meta.name
    root = target.root
    dest = root / name
    lock = load_lock(scope=target)
    existing = lock.get(name)
    new_hash = skill_folder_hash(tree, candidate)
    existed = dest.is_symlink() or dest.exists()

    if existed and not force:
        same_source = (
            existing is not None
            and existing.source == source.source
            and existing.source_url == source.url
        )
        if existing is not None and same_source:
            commit_same = bool(tree.commit) and existing.commit == tree.commit
            hash_same = bool(new_hash) and existing.skill_folder_hash == new_hash
            if commit_same or (not tree.commit and hash_same):
                links = link_skill(name, agents, force=False, scope=target)
                return SkillActionResult(
                    name=name,
                    status="unchanged",
                    message="已安装且是最新版本",
                    source=source.source,
                    old_commit=existing.commit,
                    new_commit=tree.commit,
                    path=str(dest),
                    linked=linked_agents(name, target),
                    links=links,
                    scope=target.kind,
                )
        return SkillActionResult(
            name=name,
            status="skipped",
            message="同名 skill 已存在，使用 --force 可覆盖",
            source=existing.source if existing else "",
            path=str(dest),
            scope=target.kind,
        )

    _install_skill_dir(candidate.directory, dest)
    entry = _build_lock_entry(
        source=source, tree=tree, candidate=candidate, existing=existing
    )
    lock.set(name, entry)
    save_lock(lock)
    links = link_skill(name, agents, force=force, scope=target)
    return SkillActionResult(
        name=name,
        status="updated" if existed else "installed",
        message="已覆盖安装" if existed else "已安装",
        source=source.source,
        old_commit=existing.commit if existing else "",
        new_commit=tree.commit,
        path=str(dest),
        linked=linked_agents(name, target),
        links=links,
        scope=target.kind,
    )


def plan_install_preview(
    candidate: DiscoveredSkill,
    *,
    source: Source,
    tree: SourceTree,
    agents: list[AgentSpec],
    scope: SkillScope | None = None,
) -> SkillActionResult:
    """生成 dry-run 用的预览结果（不修改任何文件）。"""
    target = scope or global_scope()
    name = candidate.meta.name if candidate.meta else candidate.directory.name
    dest = target.root / name
    existing = load_lock(scope=target).get(name)
    existed = dest.is_symlink() or dest.exists()
    if existed and existing and existing.source == source.source:
        status = "would-update"
        message = "将覆盖更新"
    elif existed:
        status = "would-overwrite"
        message = "目标已存在（需要 --force 才能覆盖）"
    else:
        status = "would-install"
        message = "将安装"
    return SkillActionResult(
        name=name,
        status=status,
        message=message,
        source=source.source,
        old_commit=existing.commit if existing else "",
        new_commit=tree.commit,
        old_hash=existing.skill_folder_hash if existing else "",
        new_hash=skill_folder_hash(tree, candidate),
        path=str(dest),
        linked=[spec.key for spec in agents],
        scope=target.kind,
    )


def _resolve_installed_names(
    names: list[str],
    *,
    include_lock: bool = False,
    scope: SkillScope | None = None,
) -> list[str]:
    target = scope or global_scope()
    installed = set(installed_skill_names(target))
    lock = load_lock(scope=target) if include_lock else None
    known = set(installed)
    if lock is not None:
        known.update(lock.skills)
    if not known:
        raise LunaError(f"当前没有已安装的{target.label} skills。")
    missing = [name for name in names if name not in known]
    if missing:
        suggestions: list[str] = []
        for name in missing:
            matches = difflib.get_close_matches(name, sorted(known), n=1, cutoff=0.5)
            if matches:
                suggestions.append(f"{name} → {matches[0]}")
        hint = f"（相近：{'、'.join(suggestions)}）" if suggestions else ""
        raise LunaError(
            f"没有找到{target.label}已安装的 skill：{', '.join(missing)}{hint}；"
            f"可用：{', '.join(sorted(known))}"
        )
    return list(dict.fromkeys(names))


def remove_skills(
    names: list[str] | None = None,
    *,
    all_flag: bool = False,
    dry_run: bool = False,
    scope: SkillScope | None = None,
) -> list[SkillActionResult]:
    """删除指定作用域的 skills、对应 agent 软链接和 lock 记录。"""
    target = scope or global_scope()
    lock = load_lock(scope=target)
    if all_flag:
        targets = sorted(set(installed_skill_names(target)) | set(lock.skills))
        if not targets:
            raise LunaError(f"当前没有已安装的{target.label} skills。")
    else:
        if not names:
            raise LunaError("请指定要移除的 skill 名称，或使用 --all 移除全部。")
        targets = _resolve_installed_names(
            names, include_lock=True, scope=target
        )

    root = target.root
    all_agents = list(agent_specs(scope=target).values())
    results: list[SkillActionResult] = []
    changed_lock = False
    for name in targets:
        path = root / name
        entry = lock.get(name)
        entry_source = entry.source if entry else ""
        if dry_run:
            results.append(
                SkillActionResult(
                    name=name,
                    status="would-remove",
                    message="将移除",
                    path=str(path),
                    source=entry_source,
                    scope=target.kind,
                )
            )
            continue
        links = unlink_skill(name, all_agents, scope=target)
        if path.is_symlink() or path.exists():
            _remove_path(path)
        if lock.remove(name):
            changed_lock = True
        results.append(
            SkillActionResult(
                name=name,
                status="removed",
                message="已移除",
                path=str(path),
                source=entry_source,
                links=links,
                scope=target.kind,
            )
        )
    if changed_lock and not dry_run:
        save_lock(lock)
    return results


def _source_from_entry(entry: LockEntry) -> Source:
    source_type = entry.source_type or "git"
    url = entry.source_url or entry.source
    if source_type == "local":
        return Source(
            raw=entry.source,
            kind="local",
            source=entry.source,
            url=url,
            ref=entry.ref or None,
        )
    if source_type == "github":
        return Source(
            raw=entry.source,
            kind="github",
            source=entry.source,
            url=url or f"https://github.com/{entry.source}.git",
            ref=entry.ref or None,
        )
    return Source(
        raw=entry.source,
        kind="git",
        source=entry.source,
        url=url,
        ref=entry.ref or None,
    )


def _find_entry_candidate(
    name: str, entry: LockEntry, candidates: list[DiscoveredSkill]
) -> DiscoveredSkill | None:
    wanted = (entry.skill_path or "").replace("\\", "/").lower()
    if wanted:
        for candidate in candidates:
            if candidate.rel_skill_path.lower() == wanted:
                return candidate
    for candidate in candidates:
        if candidate.meta is not None and candidate.meta.name == name:
            return candidate
    return None


def _agents_for_names(
    keys: list[str], scope: SkillScope | None = None
) -> list[AgentSpec]:
    specs = agent_specs(scope)
    return [specs[key] for key in keys if key in specs]


def resolve_update_names(
    lock: SkillLock, names: list[str] | None = None
) -> list[str]:
    """校验要更新的 skill 名称，并返回去重后的目标列表。"""
    if not names:
        return sorted(lock.skills)
    missing = [name for name in names if name not in lock.skills]
    if missing:
        matches = difflib.get_close_matches(
            missing[0], list(lock.skills), n=1, cutoff=0.5
        )
        hint = f"，你是不是想找 {matches[0]}？" if matches else ""
        raise LunaError(
            f"没有找到可更新的 skill：{', '.join(missing)}{hint}"
            "（只有通过 luna skills add 安装并记录了来源的 skill 才能更新）"
        )
    return list(dict.fromkeys(names))


def update_skills(
    names: list[str] | None = None,
    *,
    apply: bool = True,
    scope: SkillScope | None = None,
) -> list[SkillActionResult]:
    """检查并更新指定作用域内已安装的 skills（喵~）。

    apply=False 时只检查不写入，用于 --check / --dry-run。
    """
    target = scope or global_scope()
    lock = load_lock(scope=target)
    if not lock.skills:
        return []
    target_names = resolve_update_names(lock, names)

    # 按来源分组，同一个仓库只查询 / 克隆一次
    groups: dict[tuple[str, str, str], list[str]] = {}
    for name in target_names:
        entry = lock.skills[name]
        key = (
            entry.source_type or "git",
            entry.source_url or entry.source,
            entry.ref or "",
        )
        groups.setdefault(key, []).append(name)

    results: dict[str, SkillActionResult] = {}
    root = target.root
    lock_changed = False

    for group_names in groups.values():
        first_entry = lock.skills[group_names[0]]
        source = _source_from_entry(first_entry)
        if source.kind != "local":
            try:
                latest = git_latest_commit(source.url, source.ref)
            except LunaError as exc:
                for name in group_names:
                    entry = lock.skills[name]
                    results[name] = SkillActionResult(
                        name=name,
                        status="failed",
                        message=str(exc),
                        source=entry.source,
                        old_commit=entry.commit,
                        scope=target.kind,
                    )
                continue
            all_current = all(
                lock.skills[name].commit == latest
                and (
                    (root / name).exists()
                    or (root / name).is_symlink()
                )
                for name in group_names
            )
            if all_current:
                for name in group_names:
                    entry = lock.skills[name]
                    results[name] = SkillActionResult(
                        name=name,
                        status="unchanged",
                        message="已是最新版本",
                        source=entry.source,
                        old_commit=entry.commit,
                        new_commit=latest,
                        path=str(root / name),
                        scope=target.kind,
                    )
                continue
        try:
            with materialize_source(source) as tree:
                candidates = discover_for_source(source, tree)
                for name in group_names:
                    entry = lock.skills[name]
                    candidate = _find_entry_candidate(name, entry, candidates)
                    if candidate is None:
                        results[name] = SkillActionResult(
                            name=name,
                            status="failed",
                            message=f"上游已不存在该 skill（原路径 {entry.skill_path or '-'}）",
                            source=entry.source,
                            old_commit=entry.commit,
                            scope=target.kind,
                        )
                        continue
                    if not candidate.valid or candidate.meta is None:
                        results[name] = SkillActionResult(
                            name=name,
                            status="failed",
                            message=f"上游版本无效：{candidate.error}",
                            source=entry.source,
                            old_commit=entry.commit,
                            scope=target.kind,
                        )
                        continue
                    dest = root / name
                    dest_exists = dest.is_symlink() or dest.exists()
                    new_hash = skill_folder_hash(tree, candidate)
                    commit_differs = (
                        bool(entry.commit)
                        and bool(tree.commit)
                        and entry.commit != tree.commit
                    )
                    if not dest_exists:
                        content_changed = True
                    elif new_hash and entry.skill_folder_hash:
                        content_changed = new_hash != entry.skill_folder_hash
                    elif tree.commit and entry.commit:
                        content_changed = commit_differs
                    else:
                        content_changed = True

                    if not content_changed:
                        commit_stale = entry.commit != tree.commit
                        message = (
                            "上游有新提交，但 skill 内容没有变化"
                            if commit_stale
                            else "已是最新版本"
                        )
                        if commit_stale and apply:
                            updated = _build_lock_entry(
                                source=source,
                                tree=tree,
                                candidate=candidate,
                                existing=entry,
                            )
                            lock.set(name, updated)
                            lock_changed = True
                        results[name] = SkillActionResult(
                            name=name,
                            status="unchanged",
                            message=message,
                            source=entry.source,
                            old_commit=entry.commit,
                            new_commit=tree.commit,
                            old_hash=entry.skill_folder_hash,
                            new_hash=new_hash,
                            path=str(dest),
                            scope=target.kind,
                        )
                        continue
                    if not apply:
                        results[name] = SkillActionResult(
                            name=name,
                            status="available",
                            message=(
                                "本地目录缺失，可重新安装" if not dest_exists else "有新版本"
                            ),
                            source=entry.source,
                            old_commit=entry.commit,
                            new_commit=tree.commit,
                            old_hash=entry.skill_folder_hash,
                            new_hash=new_hash,
                            scope=target.kind,
                        )
                        continue

                    _install_skill_dir(candidate.directory, dest)
                    updated = _build_lock_entry(
                        source=source,
                        tree=tree,
                        candidate=candidate,
                        existing=entry,
                    )
                    lock.set(name, updated)
                    lock_changed = True
                    previously_linked = linked_agents(name, target)
                    links: list[LinkOutcome] = []
                    if previously_linked:
                        links = link_skill(
                            name,
                            _agents_for_names(previously_linked, target),
                            force=False,
                            scope=target,
                        )
                    results[name] = SkillActionResult(
                        name=name,
                        status="updated",
                        message="已更新",
                        source=entry.source,
                        old_commit=entry.commit,
                        new_commit=tree.commit,
                        old_hash=entry.skill_folder_hash,
                        new_hash=new_hash,
                        path=str(dest),
                        linked=linked_agents(name, target),
                        links=links,
                        scope=target.kind,
                    )
        except LunaError as exc:
            for name in group_names:
                if name in results:
                    continue
                entry = lock.skills[name]
                results[name] = SkillActionResult(
                    name=name,
                    status="failed",
                    message=str(exc),
                    source=entry.source,
                    old_commit=entry.commit,
                    scope=target.kind,
                )

    if lock_changed and apply:
        save_lock(lock)
    return [results[name] for name in target_names if name in results]


def init_skill(
    name: str,
    *,
    description: str | None = None,
    project: bool = False,
    force: bool = False,
    scope: SkillScope | None = None,
) -> Path:
    """创建一个新的 SKILL.md 模板（全局或项目作用域，喵~）。"""
    clean = name.strip()
    if (
        not clean
        or len(clean) > MAX_NAME_LENGTH
        or not NAME_PATTERN.match(clean)
    ):
        raise LunaError(
            "skill 名称只能包含小写字母、数字和连字符，且不能以连字符开头或结尾（1-64 个字符）。"
        )
    target = scope or (project_scope() if project else global_scope())
    root = target.root
    dest = root / clean
    skill_file = dest / "SKILL.md"
    if skill_file.exists() and not force:
        raise LunaError(f"skill 已存在：{skill_file}（使用 --force 可覆盖 SKILL.md）")

    desc = (description or "").strip() or "TODO：描述这个 skill 的用途、能力和触发时机。"
    title = " ".join(part.capitalize() for part in clean.split("-"))
    content = (
        "---\n"
        f"name: {clean}\n"
        f"description: {desc}\n"
        "---\n"
        "\n"
        f"# {title}\n"
        "\n"
        "在这里编写 skill 的说明、步骤和示例。\n"
    )
    try:
        dest.mkdir(parents=True, exist_ok=True)
        skill_file.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise LunaError(f"无法创建 skill 文件 {skill_file}：{exc}") from exc
    return skill_file
