"""luna 自己的缓存管理：搜索、探测、版本和更新检查缓存。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from luna.models import SearchResult
from luna.paths import cache_dir

SEARCH = "search"
PROBE = "probe"
VERSIONS = "versions"
OUTDATED = "outdated"
CACHE_SECTIONS = (SEARCH, PROBE, VERSIONS, OUTDATED)
SECTION_LABELS = {
    SEARCH: "搜索缓存",
    PROBE: "探测缓存",
    VERSIONS: "版本缓存",
    OUTDATED: "更新检查缓存",
}
SECTION_FILES = {
    PROBE: "probe.json",
    VERSIONS: "versions.json",
    OUTDATED: "outdated.json",
}
SECTION_ALIASES = {
    "search": SEARCH,
    "s": SEARCH,
    "probe": PROBE,
    "availability": PROBE,
    "versions": VERSIONS,
    "version": VERSIONS,
    "v": VERSIONS,
    "outdated": OUTDATED,
    "updates": OUTDATED,
    "update": OUTDATED,
    "old": OUTDATED,
}
AUX_CACHE_FILES = ("probe.json", "versions.json", "outdated.json")


def search_cache_dir() -> Path:
    return cache_dir() / "search"


def cache_section_path(section: str | None = None) -> Path:
    """返回缓存根目录或某个缓存分类的路径（喵~）。"""
    if section is None:
        return cache_dir()
    token = section.strip().lower()
    if token in {"all", "root", "."}:
        return cache_dir()
    normalized = SECTION_ALIASES.get(token)
    if normalized is None:
        choices = "、".join(CACHE_SECTIONS)
        raise ValueError(f"未知的缓存类型：{section}（可选：{choices}）")
    if normalized == SEARCH:
        return search_cache_dir()
    return cache_dir() / SECTION_FILES[normalized]


@dataclass
class CacheEntry:
    path: Path
    manager: str
    query: str
    created: float
    size: int
    results: int = 0
    expired: bool = False

    @property
    def age(self) -> int:
        return max(0, int(time.time() - self.created))


@dataclass
class CacheSectionUsage:
    """某个缓存分类占用的文件数和字节数。"""

    name: str
    path: Path
    files: int
    bytes: int

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "label": SECTION_LABELS[self.name],
            "path": str(self.path),
            "files": self.files,
            "bytes": self.bytes,
        }


@dataclass
class ClearResult:
    """一次缓存清理操作的结果。"""

    section: str
    files: int
    bytes: int

    def to_dict(self) -> dict[str, object]:
        return {
            "section": self.section,
            "label": SECTION_LABELS[self.section],
            "files": self.files,
            "bytes": self.bytes,
        }


@dataclass
class PruneReport:
    """过期 / 损坏缓存的清理报告。"""

    expired_search: int = 0
    corrupt_search: int = 0
    temp_search: int = 0
    expired_probe: int = 0
    expired_versions: int = 0
    corrupt_aux: int = 0
    freed_bytes: int = 0

    @property
    def changed(self) -> bool:
        return bool(
            self.expired_search
            or self.corrupt_search
            or self.temp_search
            or self.expired_probe
            or self.expired_versions
            or self.corrupt_aux
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "expiredSearch": self.expired_search,
            "corruptSearch": self.corrupt_search,
            "tempSearch": self.temp_search,
            "expiredProbe": self.expired_probe,
            "expiredVersions": self.expired_versions,
            "corruptAux": self.corrupt_aux,
            "freedBytes": self.freed_bytes,
            "changed": self.changed,
        }


def _safe_token(text: str) -> str:
    token = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")
    return token[:24] or "query"


def _entry_path(manager: str, query: str) -> Path:
    digest = hashlib.sha256(f"{manager}\0{query}".encode()).hexdigest()[:16]
    return search_cache_dir() / f"{manager}-{_safe_token(query)}-{digest}.json"


def read_search_cache(manager: str, query: str, ttl: int) -> list[SearchResult] | None:
    """读取未过期的搜索缓存；不存在、损坏或过期时返回 None。"""
    if ttl <= 0:
        return None
    path = _entry_path(manager, query)
    if not path.exists():
        return None

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict):
        return None
    created = data.get("created")
    if not isinstance(created, (int, float)) or time.time() - created > ttl:
        return None

    raw_results = data.get("results")
    if not isinstance(raw_results, list):
        return None
    results: list[SearchResult] = []
    for item in raw_results:
        result = SearchResult.from_dict(item)
        if result is not None:
            results.append(result)
    return results


def write_search_cache(manager: str, query: str, results: list[SearchResult]) -> None:
    path = _entry_path(manager, query)
    tmp: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "manager": manager,
            "query": query,
            "created": int(time.time()),
            "results": [result.to_dict() for result in results],
        }
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        # 缓存写入失败不影响搜索结果本身
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass


def list_entries(ttl: int | None = None) -> list[CacheEntry]:
    """读取搜索缓存条目；传入 ttl 时标记是否已过期（喵~）。"""
    directory = search_cache_dir()
    if not directory.is_dir():
        return []

    now = time.time()
    entries: list[CacheEntry] = []
    for path in sorted(directory.glob("*.json")):
        if path.name.startswith("."):
            continue
        try:
            stat = path.stat()
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        manager = str(data.get("manager", "?"))
        query = str(data.get("query", "?"))
        created = data.get("created")
        created = float(created) if isinstance(created, (int, float)) else stat.st_mtime
        raw_results = data.get("results")
        count = len(raw_results) if isinstance(raw_results, list) else 0
        expired = False
        if ttl is not None:
            expired = ttl <= 0 or now - created > ttl
        entries.append(
            CacheEntry(
                path=path,
                manager=manager,
                query=query,
                created=created,
                size=stat.st_size,
                results=count,
                expired=expired,
            )
        )
    return entries


def _path_stats(path: Path) -> tuple[int, int]:
    """返回 (文件数, 字节数)，对目录递归统计，不抛出异常。"""
    try:
        if path.is_symlink() or path.is_file():
            try:
                return 1, path.lstat().st_size
            except OSError:
                return 0, 0
        if not path.is_dir():
            return 0, 0
        try:
            children = list(path.iterdir())
        except OSError:
            return 0, 0
    except OSError:
        return 0, 0

    files = 0
    total = 0
    for child in children:
        if child.is_dir() and not child.is_symlink():
            child_files, child_size = _path_stats(child)
            files += child_files
            total += child_size
        else:
            try:
                total += child.lstat().st_size
            except OSError:
                continue
            files += 1
    return files, total


def cache_section_usages() -> list[CacheSectionUsage]:
    """按分类返回缓存占用情况。"""
    usages: list[CacheSectionUsage] = []
    for name in CACHE_SECTIONS:
        path = cache_section_path(name)
        files, size = _path_stats(path)
        usages.append(CacheSectionUsage(name=name, path=path, files=files, bytes=size))
    return usages


def cache_stats() -> tuple[int, int]:
    """返回 luna 缓存的文件数量和总字节数（含探测 / 版本 / 更新缓存）。"""
    count = 0
    total = 0
    for usage in cache_section_usages():
        count += usage.files
        total += usage.bytes
    return count, total


def _remove_path(path: Path) -> bool:
    """删除文件或目录，返回是否成功。"""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
        else:
            return False
    except OSError:
        return False
    return True


def _remove_if(path: Path, dry_run: bool) -> bool:
    """dry-run 时只判断是否存在，否则真正删除（喵~）。"""
    if dry_run:
        return path.exists() or path.is_symlink()
    return _remove_path(path)


def _clear_search_directory(directory: Path, *, dry_run: bool) -> tuple[int, int]:
    files, size = _path_stats(directory)
    if dry_run or not directory.is_dir():
        return files, size
    try:
        entries = list(directory.iterdir())
    except OSError:
        return 0, 0
    for entry in entries:
        _remove_path(entry)
    return files, size


def clear_cache_sections(
    sections: Iterable[str] | None = None,
    *,
    dry_run: bool = False,
) -> list[ClearResult]:
    """清理指定分类的缓存（默认全部），返回每个分类的文件数和字节数。"""
    selected = list(dict.fromkeys(sections or CACHE_SECTIONS))
    results: list[ClearResult] = []
    for section in selected:
        if section == SEARCH:
            files, size = _clear_search_directory(
                search_cache_dir(), dry_run=dry_run
            )
            results.append(ClearResult(section=section, files=files, bytes=size))
            continue

        path = cache_section_path(section)
        files, size = _path_stats(path)
        if not dry_run and (path.exists() or path.is_symlink()):
            _remove_path(path)
        results.append(ClearResult(section=section, files=files, bytes=size))
    return results


def clear_cache() -> tuple[int, int]:
    """清空 luna 自己的缓存，返回 (删除文件数, 释放字节数)。"""
    results = clear_cache_sections()
    return (
        sum(result.files for result in results),
        sum(result.bytes for result in results),
    )


def _write_json_atomic(path: Path, data: object) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError:
        return False
    return True


def _prune_search(ttl: int, report: PruneReport, *, dry_run: bool) -> None:
    directory = search_cache_dir()
    if not directory.is_dir():
        return
    now = time.time()
    try:
        entries = list(directory.iterdir())
    except OSError:
        return
    for entry in entries:
        try:
            size = _path_stats(entry)[1]
        except OSError:
            continue
        if entry.is_dir() and not entry.is_symlink():
            if _remove_if(entry, dry_run):
                report.temp_search += 1
                report.freed_bytes += size
            continue
        if entry.name.startswith(".") or entry.suffix != ".json":
            if _remove_if(entry, dry_run):
                report.temp_search += 1
                report.freed_bytes += size
            continue
        try:
            data = json.loads(entry.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            if _remove_if(entry, dry_run):
                report.corrupt_search += 1
                report.freed_bytes += size
            continue
        created = data.get("created") if isinstance(data, dict) else None
        if not isinstance(created, (int, float)):
            if _remove_if(entry, dry_run):
                report.corrupt_search += 1
                report.freed_bytes += size
            continue
        if (ttl <= 0 or now - created > ttl) and _remove_if(entry, dry_run):
            report.expired_search += 1
            report.freed_bytes += size


def _prune_probe(report: PruneReport, *, dry_run: bool, now: float) -> None:
    from luna.probe import AVAILABILITY_TTL, probe_path

    path = probe_path()
    if not path.is_file():
        return
    size = _path_stats(path)[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = None
    if not isinstance(data, dict):
        if _remove_if(path, dry_run):
            report.corrupt_aux += 1
            report.freed_bytes += size
        return
    checked = data.get("checked")
    if not isinstance(checked, (int, float)):
        if _remove_if(path, dry_run):
            report.corrupt_aux += 1
            report.freed_bytes += size
        return
    if now - checked >= AVAILABILITY_TTL and _remove_if(path, dry_run):
        report.expired_probe += 1
        report.freed_bytes += size


def _prune_versions(report: PruneReport, *, dry_run: bool, now: float) -> None:
    from luna.probe import VERSION_FAILURE_TTL, VERSION_TTL, versions_path

    path = versions_path()
    if not path.is_file():
        return
    try:
        size = _path_stats(path)[1]
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        if _remove_if(path, dry_run):
            report.corrupt_aux += 1
            report.freed_bytes += size
        return
    if not isinstance(data, dict):
        if _remove_if(path, dry_run):
            report.corrupt_aux += 1
            report.freed_bytes += size
        return

    kept: dict[str, object] = {}
    removed = 0
    for name, entry in data.items():
        if not isinstance(entry, dict):
            removed += 1
            continue
        checked = entry.get("checked")
        version = entry.get("version")
        if not isinstance(checked, (int, float)) or not (
            version is None or isinstance(version, str)
        ):
            removed += 1
            continue
        ttl = VERSION_TTL if isinstance(version, str) else VERSION_FAILURE_TTL
        if now - checked >= ttl:
            removed += 1
            continue
        kept[name] = entry

    if removed == 0:
        return
    if not kept:
        if _remove_if(path, dry_run):
            report.expired_versions += removed
            report.freed_bytes += size
        return
    serialized = json.dumps(
        kept, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    if dry_run or _write_json_atomic(path, kept):
        report.expired_versions += removed
        report.freed_bytes += max(0, size - len(serialized))


def _prune_outdated(report: PruneReport, *, dry_run: bool) -> None:
    from luna.probe import outdated_path

    path = outdated_path()
    if not path.is_file():
        return
    size = _path_stats(path)[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = None
    valid = (
        isinstance(data, dict)
        and isinstance(data.get("checked"), (int, float))
        and isinstance(data.get("managers"), dict)
    )
    if not valid and _remove_if(path, dry_run):
        report.corrupt_aux += 1
        report.freed_bytes += size


def prune_cache(ttl: int, *, dry_run: bool = False) -> PruneReport:
    """清理过期的搜索 / 探测 / 版本缓存以及损坏、临时文件。

    ``outdated.json`` 只清理损坏文件，不删除仍有效的更新检查结果，方便
    ``luna outdated --cached`` 继续使用（喵~）。
    """
    report = PruneReport()
    now = time.time()
    _prune_search(ttl, report, dry_run=dry_run)
    _prune_probe(report, dry_run=dry_run, now=now)
    _prune_versions(report, dry_run=dry_run, now=now)
    _prune_outdated(report, dry_run=dry_run)
    return report


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{num_bytes} B"
