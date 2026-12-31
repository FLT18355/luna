"""管理器可用性、版本和更新检查结果的本地缓存。"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from luna.catalog import DETECTION_ORDER, MANAGER_EXECUTABLES
from luna.ignore import is_ignored
from luna.paths import cache_dir

AVAILABILITY_TTL = 120
VERSION_TTL = 86400
VERSION_FAILURE_TTL = 3600


def probe_path() -> Path:
    return cache_dir() / "probe.json"


def versions_path() -> Path:
    return cache_dir() / "versions.json"


def outdated_path() -> Path:
    return cache_dir() / "outdated.json"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_json(path: Path, data: object) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def scan_available() -> dict[str, str | None]:
    """扫描 PATH，一次性找出所有内置管理器的可执行文件路径。"""
    result: dict[str, str | None] = {name: None for name in MANAGER_EXECUTABLES}
    wanted = {executable: name for name, executable in MANAGER_EXECUTABLES.items()}
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not wanted:
            break
        if not directory:
            continue
        try:
            with os.scandir(directory) as entries:
                found = {entry.name: entry.path for entry in entries if entry.name in wanted}
        except OSError:
            continue
        for command, full_path in found.items():
            name = wanted.get(command)
            if name is None:
                continue
            try:
                if os.path.isfile(full_path) and os.access(full_path, os.X_OK):
                    result[name] = full_path
                    wanted.pop(command, None)
            except OSError:
                continue
    return result


def available_map(*, refresh: bool = False) -> dict[str, str | None]:
    """返回 管理器名 -> 可执行文件路径 的映射，默认使用短时缓存。"""
    now = time.time()
    if not refresh:
        cached = _read_json(probe_path())
        if isinstance(cached, dict):
            checked = cached.get("checked")
            available = cached.get("available")
            if (
                isinstance(checked, (int, float))
                and now - checked < AVAILABILITY_TTL
                and isinstance(available, dict)
            ):
                return {
                    name: available.get(name) if isinstance(available.get(name), str) and available.get(name) else None
                    for name in MANAGER_EXECUTABLES
                }
    available = scan_available()
    _write_json(probe_path(), {"checked": int(now), "available": available})
    return available


def available_classes(available: dict[str, str | None] | None = None) -> list[type]:
    """返回当前可用的管理器类列表。"""
    from luna.registry import all_managers

    mapping = available if available is not None else available_map()
    return [cls for cls in all_managers() if mapping.get(cls.name)]


def default_manager(
    config: Any,
    available: dict[str, str | None] | None = None,
) -> tuple[str | None, str]:
    """不加载管理器适配器，快速判断默认管理器和来源。"""
    mapping = available if available is not None else available_map()
    if config.default:
        if mapping.get(config.default):
            return config.default, "来自配置"
        return None, "配置的默认管理器不可用"

    for name in config.enabled:
        if mapping.get(name):
            return name, "来自配置"

    for name in DETECTION_ORDER:
        if mapping.get(name):
            return name, "自动探测"

    return None, ""


def default_manager_name(config: Any) -> str:
    name, _ = default_manager(config)
    return name or ""


def _read_versions() -> dict[str, dict[str, object]]:
    raw = _read_json(versions_path())
    if not isinstance(raw, dict):
        return {}
    return {name: entry for name, entry in raw.items() if isinstance(name, str) and isinstance(entry, dict)}


def _valid_version_entry(entry: object, now: float, *, refresh: bool) -> tuple[bool, str | None]:
    if refresh or not isinstance(entry, dict):
        return False, None
    checked = entry.get("checked")
    value = entry.get("version")
    if not isinstance(checked, (int, float)) or not (value is None or isinstance(value, str)):
        return False, None
    ttl = VERSION_TTL if isinstance(value, str) else VERSION_FAILURE_TTL
    if now - checked >= ttl:
        return False, None
    return True, value


def cached_version(cls: type, *, refresh: bool = False) -> str | None:
    """返回管理器版本，优先使用未过期的版本缓存。"""
    now = time.time()
    data = _read_versions()
    fresh, value = _valid_version_entry(data.get(cls.name), now, refresh=refresh)
    if fresh:
        return value
    try:
        version = cls.version()
    except Exception:
        version = None
    latest = _read_versions()
    latest[cls.name] = {"version": version, "checked": int(now)}
    _write_json(versions_path(), latest)
    return version


def cached_versions(classes: list[type], *, refresh: bool = False) -> dict[str, str | None]:
    """批量获取管理器版本，未命中的部分并行探测。"""
    now = time.time()
    data = _read_versions()
    results: dict[str, str | None] = {}
    pending: list[type] = []
    for cls in classes:
        fresh, value = _valid_version_entry(data.get(cls.name), now, refresh=refresh)
        if fresh:
            results[cls.name] = value
        else:
            pending.append(cls)
    if not pending:
        return results

    from concurrent.futures import ThreadPoolExecutor

    def _safe_version(cls: type) -> tuple[str, str | None]:
        try:
            return cls.name, cls.version()
        except Exception:
            return cls.name, None

    workers = min(8, len(pending))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        discovered = list(pool.map(_safe_version, pending))

    latest = _read_versions()
    for name, version in discovered:
        results[name] = version
        latest[name] = {"version": version, "checked": int(now)}
    _write_json(versions_path(), latest)
    return results


def versions_info() -> tuple[int, float | None]:
    """返回 (已缓存版本数量, 最近检查时间)。"""
    data = _read_versions()
    checked_values = [
        entry.get("checked")
        for entry in data.values()
        if isinstance(entry.get("checked"), (int, float))
    ]
    count = sum(1 for entry in data.values() if isinstance(entry.get("version"), str))
    return count, (max(checked_values) if checked_values else None)


def read_outdated_cache() -> tuple[float, dict[str, list[Any]]] | None:
    """读取更新检查缓存，返回 (检查时间, 管理器 -> OutdatedPackage 列表)。"""
    from luna.models import OutdatedPackage

    data = _read_json(outdated_path())
    if not isinstance(data, dict):
        return None
    checked = data.get("checked")
    raw = data.get("managers")
    if not isinstance(checked, (int, float)) or not isinstance(raw, dict):
        return None

    managers: dict[str, list[OutdatedPackage]] = {}
    for name, items in raw.items():
        if not isinstance(name, str) or not isinstance(items, list):
            continue
        parsed = [
            item
            for item in (OutdatedPackage.from_dict(entry) for entry in items)
            if item is not None
        ]
        managers[name] = parsed
    return float(checked), managers


def write_outdated_cache(results: dict[str, list[Any]], *, merge: bool = False) -> None:
    """写入更新检查缓存；merge 为 True 时只覆盖本次检查过的管理器。"""
    payload: dict[str, list[dict[str, str]]] = {}
    if merge:
        existing = read_outdated_cache()
        if existing is not None:
            for name, items in existing[1].items():
                payload[name] = [item.to_dict() for item in items]
    for name, items in results.items():
        payload[name] = [item.to_dict() for item in items]
    _write_json(outdated_path(), {"checked": int(time.time()), "managers": payload})


def outdated_info(
    ignore: Iterable[str] | None = None,
) -> tuple[int, int, float | None]:
    """返回 (缓存的管理器数量, 可升级包数量, 检查时间)；忽略规则内的包不计入。"""
    cached = read_outdated_cache()
    if cached is None:
        return 0, 0, None
    checked, managers = cached
    if ignore is None:
        from luna.config import load_config

        ignore = load_config().outdated_ignore
    rules = list(ignore)
    count = sum(
        1
        for name, items in managers.items()
        for item in items
        if not is_ignored(name, item.name, rules)
    )
    return len(managers), count, checked
