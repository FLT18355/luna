"""刷新本地探测缓存，供 daemon 与命令复用。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from luna.config import load_config
from luna.errors import LunaError
from luna.ignore import is_ignored
from luna.models import OutdatedPackage
from luna.probe import (
    available_classes,
    available_map,
    cached_versions,
    write_outdated_cache,
)


def collect_outdated(
    classes: list[type],
) -> tuple[dict[str, list[OutdatedPackage]], dict[str, str]]:
    """并行检查给定管理器的可升级包。

    返回 (结果, 失败信息)。超时或出错的管理器会出现在失败信息里，
    不会以空列表覆盖缓存，避免误显示成“已是最新”。
    """
    targets = [cls for cls in classes if cls.supports("outdated")]
    results: dict[str, list[OutdatedPackage]] = {}
    failures: dict[str, str] = {}
    if not targets:
        return results, failures

    def _run(cls: type) -> tuple[str, list[OutdatedPackage] | None, str | None]:
        try:
            return cls.name, cls().outdated(), None
        except LunaError as exc:
            return cls.name, None, str(exc)
        except Exception as exc:  # 单个管理器出错不影响其他管理器
            return cls.name, None, str(exc)

    workers = min(4, len(targets))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for name, items, error in pool.map(_run, targets):
            if items is None:
                failures[name] = error or "检查失败"
            else:
                results[name] = items
    return results, failures


def refresh_all(*, include_outdated: bool = True) -> dict[str, object]:
    """刷新可用性、版本和更新检查缓存，返回本次刷新摘要。"""
    available = available_map(refresh=True)
    classes = available_classes(available)
    versions = cached_versions(classes, refresh=True)

    summary: dict[str, object] = {
        "available": sum(1 for path in available.values() if path),
        "versions": sum(1 for version in versions.values() if version),
        "outdated_managers": 0,
        "outdated_packages": 0,
        "outdated_skipped": [],
    }
    if include_outdated:
        results, failures = collect_outdated(classes)
        # 全部失败时保留旧缓存，不用空结果覆盖
        if results:
            write_outdated_cache(results)
        rules = load_config().outdated_ignore
        summary["outdated_managers"] = len(results)
        summary["outdated_packages"] = sum(
            1
            for name, items in results.items()
            for item in items
            if not is_ignored(name, item.name, rules)
        )
        summary["outdated_skipped"] = sorted(failures)
    return summary
