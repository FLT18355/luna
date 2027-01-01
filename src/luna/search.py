"""多管理器搜索的共用逻辑（CLI 与 TUI 复用）。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from luna.cache import read_search_cache, write_search_cache
from luna.config import Config
from luna.models import SearchResult
from luna.probe import available_classes
from luna.registry import get_manager


@dataclass
class SearchOutcome:
    """单个管理器的搜索（或缓存）结果。"""

    manager: str
    results: list[SearchResult] = field(default_factory=list)
    cached: bool = False
    error: str | None = None


def search_manager(name: str, query: str, *, refresh: bool, ttl: int) -> SearchOutcome:
    """搜索单个管理器，优先读取未过期的缓存，实时搜索后写回缓存。"""
    cls = get_manager(name)
    if cls is None:
        return SearchOutcome(name, error=f"未知的包管理器：{name}")
    if not cls.available():
        return SearchOutcome(name, error=f"未检测到 {name}（找不到命令 {cls.executable}）")
    if not cls.supports("search"):
        return SearchOutcome(name, error=f"{name} 不支持搜索")

    mgr = cls()
    if not refresh:
        cached_results = read_search_cache(mgr.name, query, ttl)
        if cached_results is not None:
            return SearchOutcome(mgr.name, cached_results, cached=True)

    results = mgr.search(query)
    if ttl > 0:
        write_search_cache(mgr.name, query, results)
    return SearchOutcome(mgr.name, results, cached=False)


def search_all(
    query: str,
    *,
    refresh: bool,
    config: Config,
    workers: int = 8,
) -> list[SearchOutcome]:
    """并发搜索所有当前可用且支持搜索的管理器。"""
    targets = [cls for cls in available_classes() if cls.supports("search")]
    if not targets:
        return []

    def task(cls: type) -> SearchOutcome:
        try:
            return search_manager(cls.name, query, refresh=refresh, ttl=config.search_cache_ttl)
        except Exception as exc:  # noqa: BLE001 - 单个管理器失败不应影响其余结果
            reason = str(exc) or type(exc).__name__
            return SearchOutcome(cls.name, error=reason)

    with ThreadPoolExecutor(max_workers=min(workers, len(targets))) as pool:
        return list(pool.map(task, targets))
